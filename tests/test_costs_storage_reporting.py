"""Cost-evidence repository (temporary directories) and instrument reports (synthetic data)."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from cost_fixtures import (
    CONFIG,
    ENTRY,
    POLICY,
    SYMBOL,
    T0,
    commission,
    eurusd_rate,
    fills,
    full_evidence,
    prov,
    quotes,
    request,
    spec,
    swap,
)

from johanna.risk.costs.calculator import calculate
from johanna.risk.costs.models import Category, SourceType, SpreadAssumption, Status
from johanna.risk.costs.reporting import instrument_report, render_markdown
from johanna.risk.costs.repository import CostEvidenceRepository, RepositoryError

ROOT = Path(__file__).resolve().parent.parent


# ================================================================ repository
def test_round_trip_preserves_every_record_exactly(tmp_path) -> None:
    repo = CostEvidenceRepository(tmp_path / "costs")
    records = full_evidence() + [eurusd_rate()]
    ids = [repo.add(r) for r in records]
    assert ids == [r.evidence_id for r in records]
    for record in records:
        loaded = repo.get(record.evidence_id)
        assert loaded == record and loaded.evidence_id == record.evidence_id
    assert {r.evidence_id for r in repo.records()} == set(ids)
    assert [r.evidence_id for r in repo.records(Category.COMMISSION)] == [commission().evidence_id]
    assert len(repo.records(broker_symbol=SYMBOL)) == len(records)


def test_storage_is_immutable_and_idempotent(tmp_path) -> None:
    repo = CostEvidenceRepository(tmp_path)
    first = repo.add(commission())
    path = tmp_path / "evidence" / "COMMISSION" / f"{first}.json"
    before = path.read_bytes()
    assert repo.add(commission()) == first and path.read_bytes() == before
    assert repo.add(commission("8")) != first  # a different record gets its own id
    assert not list(tmp_path.rglob(".tmp-*"))  # no temporary leftovers


def test_tampered_or_renamed_records_fail_closed(tmp_path) -> None:
    repo = CostEvidenceRepository(tmp_path)
    eid = repo.add(commission())
    path = tmp_path / "evidence" / "COMMISSION" / f"{eid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["record"]["value"] = "0.5"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RepositoryError, match="integrity"):
        repo.get(eid)
    with pytest.raises(RepositoryError, match="integrity"):
        repo.records()  # one corrupt file fails the whole listing
    path.unlink()
    good = repo.add(commission())
    renamed = path.with_name("ev-" + "0" * 32 + ".json")
    (tmp_path / "evidence" / "COMMISSION" / f"{good}.json").rename(renamed)
    with pytest.raises(RepositoryError, match="does not match"):
        repo.records()


def test_invalid_stored_content_is_rejected_on_load(tmp_path) -> None:
    repo = CostEvidenceRepository(tmp_path)
    eid = repo.add(commission())
    path = tmp_path / "evidence" / "COMMISSION" / f"{eid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["record"]["provenance"]["status"] = "EXPIRED"  # derived status, never storable
    body = {k: v for k, v in data.items() if k != "integrity_sha256"}
    from johanna.risk.costs.repository import _sha

    data["integrity_sha256"] = _sha(body)  # resealed by hand
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RepositoryError, match="invalid record"):
        repo.get(eid)


def test_production_data_directory_is_refused_without_touching_it() -> None:
    with pytest.raises(RepositoryError, match="protected data"):
        CostEvidenceRepository(ROOT / "data" / "costs")


def test_derived_calculations_are_kept_apart_and_traceable(tmp_path) -> None:
    repo = CostEvidenceRepository(tmp_path)
    ids = [repo.add(r) for r in full_evidence()]
    estimate = calculate(request(), full_evidence(), CONFIG, calculated_at=T0)
    did = repo.add_derived("trade_cost_estimate", estimate.describe(), list(estimate.evidence_ids))
    derived = repo.get_derived(did)
    assert derived["inputs"] == sorted(estimate.evidence_ids) and set(derived["inputs"]) == set(ids)
    assert derived["payload"]["total"] == "52.00000"
    assert (tmp_path / "derived" / f"{did}.json").is_file()
    assert not list((tmp_path / "evidence").rglob("dv-*"))
    with pytest.raises(RepositoryError, match="not found"):
        repo.add_derived("x", {}, ["ev-" + "f" * 32])


def test_no_credentials_can_reach_storage() -> None:
    with pytest.raises(ValueError, match="credential"):
        prov(Category.COMMISSION, notes="api_key=XYZ")


# ================================================================ reporting
def report(evidence, **kw):
    return instrument_report(SYMBOL, evidence, at=ENTRY, policy=POLICY, **kw)


def test_complete_evidence_report() -> None:
    r = report(full_evidence())
    assert r["status"] == "COST_EVIDENCE_COMPLETE"
    assert r["sections"]["SPREAD"]["distribution"]["p95"] == "0.00020"
    assert r["sections"]["SLIPPAGE"]["statistics"]["n"] == 60
    assert "PER_LOT_ROUND_TRIP" in r["sections"]["COMMISSION"]["convention"]
    assert r["sections"]["SWAP"]["terms"]["triple_weekday"] == 2
    assert r["sections"]["INSTRUMENT"]["specification"]["contract_size"] == "100000"
    assert r["last_evidence_update"] == T0.isoformat()
    assert "# Cost evidence: EURUSDz" in render_markdown(r)


def test_estimated_evidence_is_partial_not_complete() -> None:
    p = prov(Category.SPREAD, Status.ESTIMATED, SourceType.ESTIMATE, estimation_method="2 pips")
    evidence = [e for e in full_evidence() if e.provenance.category != Category.SPREAD]
    r = report(evidence + [SpreadAssumption(p, Decimal("0.0002"))])
    assert r["status"] == "COST_EVIDENCE_PARTIAL" and r["estimated_categories"] == ["SPREAD"]


def test_missing_and_expired_evidence_is_incomplete_or_partial() -> None:
    assert report([])["status"] == "COST_EVIDENCE_INCOMPLETE"
    r = report([spec(), quotes()])
    assert r["status"] == "COST_EVIDENCE_PARTIAL"
    assert set(r["missing_or_unusable"]) == {"COMMISSION", "SWAP", "SLIPPAGE"}
    expired = commission(provenance=prov(Category.COMMISSION, end=ENTRY - timedelta(days=1)))
    r = report([expired])
    assert r["status"] == "COST_EVIDENCE_INCOMPLETE"
    assert r["sections"]["COMMISSION"]["assessments"][0]["effective"] == "EXPIRED"


def test_conflicting_evidence_report_is_invalid() -> None:
    r = report(full_evidence() + [swap("-6")])
    assert r["status"] == "COST_EVIDENCE_INVALID" and r["conflicts"] == ["SWAP"]


def test_report_lists_conversion_evidence_and_context() -> None:
    r = report(full_evidence() + [eurusd_rate()])
    assert r["conversion_rates"][0]["pair"] == "EUR/USD"
    assert r["context"] == [["SyntheticTestBroker", "-", "-"]] or r["context"] == [
        ("SyntheticTestBroker", "-", "-")
    ]


def test_a_calculated_number_does_not_make_evidence_complete() -> None:
    evidence = [spec(), quotes(), fills()]  # no commission, no swap
    estimate = calculate(request(), evidence, CONFIG, calculated_at=T0)
    assert estimate.known_subtotal > 0 and estimate.total is None
    r = report(evidence, estimates=[estimate])
    assert r["status"] == "COST_EVIDENCE_PARTIAL"
    assert r["estimated_round_trips"][0]["total"] is None
