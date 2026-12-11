"""R-Phase 4/5 journal schema v7 (STAGED): temporary databases only.

The production ``MIGRATIONS`` stays at v6 (a production migration is not authorised). These
tests start throw-away journals in ``tmp_path`` with ``MIGRATIONS_V7`` and drive the real
``DecisionCycleService`` (``r45_fixtures``) into them: fresh v7, v6 -> v7, not_installed on v6,
append-only triggers, CHECK constraints, idempotency per cycle_id and the audit chain.
"""

from __future__ import annotations

import sqlite3

import pytest
from r45_fixtures import AT as R45_AT
from r45_fixtures import M15, StubCalendar, build, buy, event, snapshot
from test_journal_store import raw, started

from johanna.intelligence.decision_cycle import DecisionCycleJournal
from johanna.persistence import journal_store as js

PAIR = "EURUSD"


def _journal(tmp_path, migrations=js.MIGRATIONS_V7):
    store = started(tmp_path, migrations=migrations)
    assert store.ready
    return store, DecisionCycleJournal(store)


def _count(tmp_path, table: str) -> int:
    with raw(tmp_path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608


def test_production_migrations_stay_at_v6() -> None:
    assert js.MIGRATIONS[-1][0] == 6
    assert js.MIGRATIONS_V7[-1][0] == 7 and js.MIGRATIONS_V7[:-1] == js.MIGRATIONS
    assert js.migration_sequence_valid(js.MIGRATIONS_V7)


def test_a_v6_journal_reports_not_installed_and_the_cycle_still_resolves(tmp_path) -> None:
    store, journal = _journal(tmp_path, js.MIGRATIONS)
    assert journal.status()["state"] == "not_installed"
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal)
    out = service.run(M15)
    assert out["journal"] == {"status": "not_installed"}
    assert out["final_decision"]["state"] == "REVIEW_MANUAL"
    with raw(tmp_path) as conn:
        assert not js.tables_installed(conn, *js.V7_TABLES)


def test_an_unstarted_journal_is_unavailable(tmp_path) -> None:
    from test_journal_store import make

    journal = DecisionCycleJournal(make(tmp_path))
    assert journal.status()["state"] == "unavailable"
    assert journal.record({}) == {"status": "unavailable"}


def test_a_fresh_v7_journal_records_every_part_of_a_cycle(tmp_path) -> None:
    store, journal = _journal(tmp_path)
    assert journal.status()["state"] == "installed"
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal)
    out = service.run(M15)
    assert out["journal"]["status"] == "recorded"
    for table in ("opportunity_cycle", "opportunity_cycle_observation", "exposure_assessment",
                  "final_decision", "decision_transition"):  # fmt: skip
        assert _count(tmp_path, table) == 1, table
    assert _count(tmp_path, "opportunity_record") == len(out["opportunity_set"]["opportunities"])
    with raw(tmp_path) as conn:
        row = conn.execute("SELECT state, reasons FROM final_decision").fetchone()
    assert row["state"] == "REVIEW_MANUAL" and "RE_APPROVED_AND_UNRESTRICTED" in row["reasons"]
    chain = store.verify_audit_chain()
    assert chain["valid"] is True and chain["rows"] >= 1


def test_calendar_restrictions_are_journalled_with_reasons(tmp_path) -> None:
    store, journal = _journal(tmp_path)
    cal = StubCalendar(snapshot([event("CPI", "USD", "High", R45_AT)]))
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal, calendar=cal)
    out = service.run(M15)
    assert out["final_decision"]["state"] == "WAIT"
    with raw(tmp_path) as conn:
        rows = conn.execute("SELECT code, reason FROM calendar_restriction").fetchall()
    assert [r["code"] for r in rows] == ["CALENDAR_EVENT_WINDOW"]
    assert "CPI (USD" in rows[0]["reason"]  # R5-D4-AC2: the veto is logged with its reason


def test_resubmitting_the_same_cycle_only_advances_the_observation(tmp_path) -> None:
    store, journal = _journal(tmp_path)
    envs = {(PAIR, "M15"): buy("M15")}
    service, _, _ = build(envs, journal=journal)
    first = service.run(M15)
    again = service.run(M15)  # in-memory idempotent replay
    assert again["idempotent_replay"] is True and again["cycle_id"] == first["cycle_id"]
    assert again["journal"] == {"status": "observed_again", "observations": 2}
    other, _, _ = build(envs, journal=journal)  # a fresh service: journal-level idempotency
    third = other.run(M15)
    assert third["journal"] == {"status": "observed_again", "observations": 3}
    assert _count(tmp_path, "opportunity_cycle") == _count(tmp_path, "final_decision") == 1
    assert _count(tmp_path, "decision_transition") == 1


def test_v6_to_v7_migration_on_a_temporary_journal(tmp_path) -> None:
    store, _ = _journal(tmp_path, js.MIGRATIONS)
    assert store.status()["schema_version"] == 6
    store.stop()
    migrated = started(tmp_path, migrations=js.MIGRATIONS_V7)
    assert migrated.ready and migrated.status()["schema_version"] == 7
    assert DecisionCycleJournal(migrated).installed()


# calendar_restriction has no row in an unrestricted cycle: covered by the next test.
@pytest.mark.parametrize("table", [t for t in js.V7_TABLES if t != "calendar_restriction"])
def test_v7_tables_are_append_only(tmp_path, table) -> None:
    store, journal = _journal(tmp_path)
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal)
    service.run(M15)
    store.stop()
    with raw(tmp_path) as conn:
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] >= 1  # noqa: S608
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(f"DELETE FROM {table}")  # noqa: S608
        if table == "opportunity_cycle_observation":
            with pytest.raises(sqlite3.DatabaseError, match="may only advance"):
                conn.execute(f"UPDATE {table} SET observations = 0")  # noqa: S608
        else:
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(f"UPDATE {table} SET recorded_utc = 'x'")  # noqa: S608


def test_the_restriction_table_is_append_only_too(tmp_path) -> None:
    store, journal = _journal(tmp_path)
    cal = StubCalendar(None, error="provider unreachable (test)")
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal, calendar=cal)
    assert service.run(M15)["final_decision"]["state"] == "WAIT"
    store.stop()
    with raw(tmp_path) as conn:
        assert conn.execute("SELECT code FROM calendar_restriction").fetchone()[0] == (
            "CALENDAR_UNAVAILABLE"
        )
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM calendar_restriction")


def test_check_constraints_refuse_an_actionable_research_record(tmp_path) -> None:
    store, journal = _journal(tmp_path)
    service, _, _ = build({(PAIR, "M15"): buy("M15")}, journal=journal)
    cid = service.run(M15)["cycle_id"]
    store.stop()
    with raw(tmp_path) as conn:
        insert = (
            "INSERT INTO opportunity_record(id, cycle_id, opportunity_id, symbol, timeframe, "
            "strategy_id, classification, re_status, content, recorded_utc) "
            "VALUES (?, ?, 'x', 'EURUSD', ?, 'trend_continuation', ?, ?, '{}', 't')"
        )
        for i, (tf, cls, status) in enumerate(
            [
                ("H1", "ACTIONABLE", "APPROVED_FOR_MANUAL_REVIEW"),  # research cannot be actionable
                ("M15", "ACTIONABLE", "UNVERIFIED"),  # actionable requires an approval
                ("M5", "CANDIDATE_ONLY", None),  # unsupported timeframe
            ]
        ):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
                conn.execute(insert, (f"id{i}", cid, tf, cls, status))
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO final_decision(id, cycle_id, state, reasons, explanation, content, "
                "recorded_utc) VALUES ('f', ?, 'REVIEW_MANUAL', '[]', 'x', '{}', 't')",
                (cid,),
            )  # a decision without reasons is refused
