"""Phase 7: API surface and persistence. Temporary storage and throw-away v7 journals only (the
production MIGRATIONS stay at v6; nothing here touches a production database)."""

from __future__ import annotations

import json

from r45_fixtures import M15, build, buy
from risk_fixtures import PRODUCTION_COSTS, make_fake
from test_journal_store import raw, started
from test_p7_risk_intelligence import position
from test_risk_api import _api, _call

from johanna.intelligence.decision_cycle import DecisionCycleJournal
from johanna.persistence import journal_store as js
from johanna.risk.risk_engine import RISK_ENGINE_VERSION


def test_proposal_api_exposes_cost_and_risk_intelligence(tmp_path) -> None:  # AP-1
    fake = make_fake()
    fake.positions = [position(risk_distance=0.002)]
    _, _, _, api = _api(tmp_path, fake=fake)
    status, body, text, headers = _call(api, "/api/risk/proposal", "symbol=EURUSD&timeframe=H1")
    assert status == "200 OK" and headers["Cache-Control"] == "no-store"
    assert body["risk_engine_version"] == RISK_ENGINE_VERSION == 9
    for key in ("exposure", "cost_impact", "blocked_checks", "categories", "allocation"):
        assert key in body
    assert body["exposure"]["correlated_group"]["members"][0]["membership"] == "correlated"
    assert body["validations"]["exposure"]["status"] == "passed"
    assert "NaN" not in text and "Infinity" not in text
    # nothing secret or identifying leaves the API
    assert "12345678" not in text and "Private Person" not in text


def test_proposal_api_with_production_costs_lists_blocked_checks(tmp_path) -> None:  # AP-2
    _, _, _, api = _api(tmp_path, costs=PRODUCTION_COSTS)
    _, body, _, _ = _call(api, "/api/risk/proposal", "symbol=EURUSD&timeframe=H1")
    assert body["status"] == "UNVERIFIED"
    assert {(b["area"], b["id"]) for b in body["blocked_checks"]} >= {
        ("per_trade_risk", "limit"),
        ("daily_risk", "limit"),
        ("per_trade_risk", "final_budget"),
    }
    assert "COST_COMMISSION_MISSING" in body["cost_impact"]["reason_codes"]


def test_cost_readiness_api_covers_m15(tmp_path) -> None:  # AP-3
    _, _, _, api = _api(tmp_path)
    status, body, _, _ = _call(api, "/api/costs/readiness")
    assert status == "200 OK"
    for item in body["instruments"]:
        assert list(item["holding"]) == ["M15", "H1", "H4", "D1"]
    assert body["label"].startswith("COST READINESS — DIAGNOSTIC ONLY")


def test_configuration_reports_the_enforced_exposure_limits(tmp_path) -> None:  # AP-4
    _, _, _, api = _api(tmp_path)
    status, body, _, _ = _call(api, "/api/configuration")
    assert status == "200 OK"
    text = json.dumps(body)
    assert '"max_open_positions": 4' in text and '"correlation_limit": 0.7' in text


def test_decision_cycle_api_payload_carries_allocation() -> None:  # AP-5
    out = build({("EURUSD", "M15"): buy("M15")})[0].run(M15)
    oset = out["opportunity_set"]
    assert oset["allocation"]["status"] == "evaluated"
    assert oset["exposure"]["enforced_limits"]["max_open_positions"] == 4
    opp = next(o for o in oset["opportunities"] if o["actionable"])
    assert opp["re"]["allocation"]["outcome"] == "allocated"
    assert opp["re"]["risk_amount"] is not None and opp["re"]["margin_required"] is not None
    assert opp["re"]["categories"] == {"rejection_reasons": [], "unverified": []}


def test_v7_journal_persists_allocation_and_categories(tmp_path) -> None:  # PS-1 / PS-2
    store = started(tmp_path, migrations=js.MIGRATIONS_V7)
    journal = DecisionCycleJournal(store)
    service, _, _ = build({("EURUSD", "M15"): buy("M15")}, journal=journal)
    out = service.run(M15)
    assert out["journal"]["status"] == "recorded"
    with raw(tmp_path) as conn:
        cycle = json.loads(conn.execute("SELECT content FROM opportunity_cycle").fetchone()[0])
        record = json.loads(
            conn.execute(
                "SELECT content FROM opportunity_record WHERE re_status IS NOT NULL"
            ).fetchone()[0]
        )
    assert cycle["allocation"]["status"] == "evaluated"
    assert record["re"]["allocation"]["outcome"] == "allocated"
    assert record["re"]["categories"] is not None
    assert store.verify_audit_chain()["valid"] is True
    # replaying the identical cycle records nothing new (idempotent)
    again = service.run(M15)
    assert again["journal"]["status"] == "observed_again"


def test_production_migrations_are_unchanged() -> None:  # PS-3
    assert js.MIGRATIONS[-1][0] == 6 and js.MIGRATIONS_V7[-1][0] == 7
