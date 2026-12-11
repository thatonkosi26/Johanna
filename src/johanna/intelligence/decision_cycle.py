"""R-Phase 4/5 orchestration: one explicitly requested opportunity cycle (read-only).

``DecisionCycleService.run(members)`` is called only by an explicit API/UI request (DD-05):
there is no loop, no timer, no background service and no scheduler. Per request:

1. validate 1-4 members (``opportunities.validate_members``; never truncated);
2. per member: one ``MarketAnalysisService.analyse`` (unchanged), the coordinator v2 decision
   recomputed from the suite (unchanged, pure), and -- for the coordinator-preferred candidate
   only (Phase 3 K1) -- one RE assessment of that same analysis (``RiskService.assess``). A
   member that fails is recorded as incomplete with its reason;
3. once per cycle: one read-only exposure sample (the existing ``exposure_read`` contract,
   unchanged) tied to the account server, and the cached economic calendar (existing adapter and
   cache; a provider fetch only when calendar runtime is enabled and authorised);
4. ``opportunities.build_opportunity_set`` -> ``event_risk.assess_calendar`` ->
   ``final_decision.resolve`` (the single owner of the final state);
5. persistence through ``DecisionCycleJournal`` (schema v7 tables, staged: ``not_installed`` on a
   v6 journal) and an in-memory idempotency record per ``cycle_id``.

Nothing here can place, modify or close an order; ``REVIEW_MANUAL`` is a review permission only.
"""

from __future__ import annotations

import copy
import json
import logging
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from johanna.integrations.adapters.economic_calendar import (
    CachedEconomicCalendar,
    CalendarAdapterError,
    ForexFactoryWeeklyJsonProvider,
    WeeklySnapshotCache,
)
from johanna.integrations.live_market import MarketUnavailable
from johanna.intelligence.event_risk import assess_calendar
from johanna.intelligence.final_decision import resolve, transition
from johanna.intelligence.opportunities import (
    AUTHORISING_STATE,
    build_opportunity_set,
    cycle_id,
    fingerprint,
    outcome_cycle_id,
    validate_members,
)
from johanna.intelligence.strategy_coordination import coordinate
from johanna.persistence.journal_store import (
    V7_TABLES,
    JournalError,
    canonical_json,
    new_ulid,
    tables_installed,
    utc_iso,
)
from johanna.risk.risk_allocation import allocate
from johanna.risk.risk_engine import RISK_POLICY, trading_day_start

LOGGER = logging.getLogger("johanna.decision_cycle")
DECISION_CYCLE_VERSION = 1
_IDEMPOTENCY_CAPACITY = 64


def _json_safe(value: Any) -> Any:
    """A JSON-serialisable deep copy (datetimes as ISO text); never NaN."""
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


# ------------------------------------------------------------------ calendar source
def _week_start(now: datetime):
    today = now.astimezone(UTC).date()
    return today - timedelta(days=today.weekday())


class CalendarDecisionSource:
    """The calendar snapshot for one cycle, through the existing adapter and cache only.

    ``fetch_allowed`` (``calendar_enabled`` and ``forex_factory_authorized``) lets the existing
    ``CachedEconomicCalendar`` refresh a stale cache (its 6 h minimum fetch interval applies);
    otherwise only the cache is read. Called only inside an explicitly requested cycle."""

    def __init__(
        self,
        snapshot_dir: Path,
        *,
        calendar_enabled: bool,
        forex_factory_authorized: bool,
        clock: Callable[[], datetime] | None = None,
        provider: Any = None,
    ) -> None:
        self.snapshot_dir = Path(snapshot_dir)
        self.calendar_enabled = bool(calendar_enabled)
        self.forex_factory_authorized = bool(forex_factory_authorized)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._provider = provider
        self.provider_calls = 0  # attempted provider fetches (diagnostics and evidence)

    @property
    def fetch_allowed(self) -> bool:
        return self.calendar_enabled and self.forex_factory_authorized

    def status(self) -> dict[str, Any]:
        return {
            "calendar_enabled": self.calendar_enabled,
            "forex_factory_authorized": self.forex_factory_authorized,
            "fetch_allowed": self.fetch_allowed,
            "mode": "on-demand inside an explicit cycle (cache first)"
            if self.fetch_allowed
            else "cache only (runtime fetch not enabled)",
            "provider_calls": self.provider_calls,
        }

    def snapshot(self) -> tuple[Any, str | None]:
        """``(CalendarSnapshot | None, error)``. Never raises."""
        now = self._clock()
        week = _week_start(now)
        cache = WeeklySnapshotCache(self.snapshot_dir)
        if not self.fetch_allowed:
            try:
                return cache.read(week), None if cache.path_for(week).exists() else (
                    "no cached snapshot for this week and runtime fetching is not enabled"
                )
            except (CalendarAdapterError, OSError) as exc:
                return None, f"the cached snapshot could not be read ({type(exc).__name__})"
        provider = self._provider or ForexFactoryWeeklyJsonProvider(authorized_for_local_cache=True)
        source = self

        class _Counting:
            """Counts real provider calls without changing the provider."""

            source = provider.source
            source_timezone = provider.source_timezone

            def fetch_week(self, *args: Any, **kwargs: Any) -> Any:
                source.provider_calls += 1
                return provider.fetch_week(*args, **kwargs)

        calendar = CachedEconomicCalendar(_Counting(), cache, clock=self._clock)
        try:
            return calendar.get_week(week), None
        except (CalendarAdapterError, OSError, ValueError) as exc:
            return None, f"calendar unavailable ({type(exc).__name__}: {exc})"


# ------------------------------------------------------------------ journal (schema v7)
class DecisionCycleJournal:
    """Append-only persistence of cycles, opportunities, exposure, calendar restrictions, final
    decisions and transitions. Idempotent per ``cycle_id`` (a resubmission only advances the
    observation count). ``not_installed`` while the journal is below schema v7 (staged)."""

    def __init__(self, store: Any, *, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))

    def installed(self) -> bool:
        if not getattr(self.store, "ready", False):
            return False
        try:
            with self.store.read() as conn:
                return tables_installed(conn, *V7_TABLES)
        except (JournalError, sqlite3.Error):
            return False

    def status(self) -> dict[str, Any]:
        if not getattr(self.store, "ready", False):
            return {"state": "unavailable", "schema": "v7 (staged)"}
        return {
            "state": "installed" if self.installed() else "not_installed",
            "schema": "v7 (staged; production journal not migrated without separate approval)",
        }

    def previous_state(self, scope: str) -> str | None:
        if not self.installed():
            return None
        with self.store.read() as conn:
            row = conn.execute(
                "SELECT to_state FROM decision_transition WHERE scope = ? "
                "ORDER BY recorded_utc DESC, id DESC LIMIT 1",
                (scope,),
            ).fetchone()
        return row["to_state"] if row else None

    def record(self, result: Mapping[str, Any]) -> dict[str, Any]:
        """Persist one resolved cycle. Returns ``{"status": "recorded" | "observed_again" |
        "not_installed" | "unavailable", ...}``. Never rewrites history."""
        if not getattr(self.store, "ready", False):
            return {"status": "unavailable"}
        if not self.installed():
            return {"status": "not_installed"}
        oset, decision = result["opportunity_set"], result["final_decision"]
        cid, now = oset["cycle_id"], self._clock()
        at = utc_iso(now)
        with self.store.write() as conn:
            seen = conn.execute(
                "SELECT observations FROM opportunity_cycle_observation WHERE cycle_id = ?",
                (cid,),
            ).fetchone()
            if seen is not None:
                conn.execute(
                    "UPDATE opportunity_cycle_observation SET observations = observations + 1, "
                    "last_seen_utc = ? WHERE cycle_id = ?",
                    (at, cid),
                )
                return {"status": "observed_again", "observations": seen["observations"] + 1}
            content = _json_safe(oset)
            conn.execute(
                "INSERT INTO opportunity_cycle(id, cycle_id, scope, cycle_instant_utc, complete, "
                "member_count, content, content_fingerprint, recorded_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(now),
                    cid,
                    oset["scope"],
                    oset["cycle_instant_utc"],
                    1 if oset["complete"] else 0,
                    len(oset["members"]),
                    canonical_json(content),
                    fingerprint(content),
                    at,
                ),
            )
            conn.execute(
                "INSERT INTO opportunity_cycle_observation(cycle_id, first_seen_utc, "
                "last_seen_utc, observations) VALUES (?, ?, ?, 1)",
                (cid, at, at),
            )
            for o in oset["opportunities"]:
                conn.execute(
                    "INSERT INTO opportunity_record(id, cycle_id, opportunity_id, symbol, "
                    "timeframe, strategy_id, classification, re_status, content, recorded_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        new_ulid(now),
                        cid,
                        o["opportunity_id"],
                        o["symbol"],
                        o["timeframe"],
                        o["strategy_id"],
                        o["classification"],
                        (o.get("re") or {}).get("status")
                        if (o.get("re") or {}).get("status")
                        in ("APPROVED_FOR_MANUAL_REVIEW", "REJECTED", "UNVERIFIED")
                        else None,
                        canonical_json(_json_safe(o)),
                        at,
                    ),
                )
            conn.execute(
                "INSERT INTO exposure_assessment(id, cycle_id, status, content, recorded_utc) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    new_ulid(now),
                    cid,
                    oset["exposure"]["status"],
                    canonical_json(_json_safe(oset["exposure"])),
                    at,
                ),
            )
            for oid, per in (result["calendar"].get("opportunities") or {}).items():
                for r in per.get("restrictions") or []:
                    conn.execute(
                        "INSERT INTO calendar_restriction(id, cycle_id, opportunity_id, code, "
                        "reason, content, recorded_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            new_ulid(now),
                            cid,
                            oid,
                            str(r.get("code")),
                            str(r.get("reason"))[:2000],
                            canonical_json(_json_safe(r)),
                            at,
                        ),
                    )
            conn.execute(
                "INSERT INTO final_decision(id, cycle_id, state, reasons, explanation, content, "
                "recorded_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(now),
                    cid,
                    decision["state"],
                    canonical_json(_json_safe(decision["reasons"])),
                    decision["explanation"],
                    canonical_json(_json_safe(decision)),
                    at,
                ),
            )
            change = result["transition"]
            conn.execute(
                "INSERT INTO decision_transition(id, scope, cycle_id, from_state, to_state, "
                "reasons, recorded_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    new_ulid(now),
                    oset["scope"],
                    cid,
                    change["from_state"],
                    change["to_state"],
                    canonical_json(change["reasons"]),
                    at,
                ),
            )
            self.store.append_audit(
                conn,
                action="decision_cycle.recorded",
                table="final_decision",
                record_id=cid,
                new={"state": decision["state"], "reasons": change["reasons"]},
                at=now,
            )
        return {"status": "recorded", "observations": 1}


# ------------------------------------------------------------------ the service
class DecisionCycleService:
    name = "decision_cycle"

    def __init__(
        self,
        analysis: Any,
        risk: Any,
        account: Any,
        live_market: Any,
        calendar: CalendarDecisionSource | None,
        journal: DecisionCycleJournal | None,
        *,
        clock: Callable[[], datetime] | None = None,
        supported_timeframes: tuple[str, ...] = ("M15", "H1", "H4", "D1"),
        guardrails: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.guardrails = guardrails  # owner guardrails (optional; None = no effect)
        self.analysis = analysis
        self.risk = risk
        self.account = account
        self.live_market = live_market
        self.calendar = calendar
        self.journal = journal
        self._clock = clock or (lambda: datetime.now(UTC))
        self.supported_timeframes = supported_timeframes
        self._lock = threading.Lock()  # one cycle at a time (explicit requests only)
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.last: dict[str, Any] | None = None
        self.runs = 0

    def _guardrail_restrictions(self) -> list[dict[str, str]] | None:
        """Owner-guardrail restrictions for this cycle; an evaluation failure is a restriction
        (fail closed), never clear."""
        if self.guardrails is None:
            return None
        try:
            state = self.guardrails()
            return [dict(r) for r in state.get("restrictions") or []]
        except Exception as exc:  # noqa: BLE001
            return [
                {
                    "code": "GUARDRAIL_UNVERIFIED",
                    "reason": f"the owner guardrails could not be evaluated ({type(exc).__name__})",
                }
            ]

    def status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "cadence": "on demand only: explicit API or dashboard request; no loop, no timer, "
            "no background service, scheduler not involved",
            "max_members": 4,
            "decision_timeframe": "M15",
            "research_timeframes": ["H1", "H4", "D1"],
            "calendar": self.calendar.status() if self.calendar else {"mode": "not configured"},
            "journal": self.journal.status() if self.journal else {"state": "not configured"},
            "execution": "DISABLED",
            "runs": self.runs,
            "last_cycle_id": (self.last or {}).get("cycle_id"),
        }

    def run(self, members: Any) -> dict[str, Any]:
        """Run one explicit cycle. Raises ``CycleRequestError`` for an invalid request."""
        normalised = validate_members(
            members, self.account.supported_pair, self.supported_timeframes
        )
        with self._lock:
            self.runs += 1
            try:
                return self._run(normalised)
            except Exception as exc:  # noqa: BLE001 - the safe default, never a 500 (review L3)
                LOGGER.warning("decision cycle evaluation failed: %s", type(exc).__name__)
                safe = resolve(None, None, instant=self._clock())
                safe["reasons"] = [
                    {
                        "code": "CYCLE_EVALUATION_FAILED",
                        "reason": f"the cycle could not be evaluated ({type(exc).__name__}): "
                        "the safe default NO_TRADE applies",
                    }
                ]
                safe["explanation"] = "No trade: the cycle could not be evaluated."
                return {
                    "decision_cycle_version": DECISION_CYCLE_VERSION,
                    "cycle_id": None,
                    "opportunity_set": None,
                    "calendar": None,
                    "final_decision": safe,
                    "transition": None,
                    "execution": "DISABLED",
                    "idempotent_replay": False,
                    "journal": {"status": "not_recorded"},
                }

    def _record(self, result: dict[str, Any]) -> dict[str, Any]:
        """Journal one result; a journal failure is reported, never raised (review M3)."""
        if self.journal is None:
            return {"status": "not_configured"}
        try:
            return self.journal.record(result)
        except JournalError as exc:
            return {"status": "error", "code": exc.code}
        except sqlite3.Error as exc:
            return {"status": "error", "code": type(exc).__name__}

    def _member(self, m: dict[str, str]) -> dict[str, Any]:
        out: dict[str, Any] = dict(m)
        try:
            envelope = self.analysis.analyse(m["symbol"], m["timeframe"])
        except Exception as exc:  # recorded as incomplete, never hidden
            out.update(status="incomplete", reason=f"analysis failed ({type(exc).__name__})")
            return out
        result = envelope.get("result") if isinstance(envelope, Mapping) else None
        block = envelope.get("strategies") if isinstance(envelope, Mapping) else None
        suite = block.get("suite") if isinstance(block, Mapping) else None
        if not isinstance(result, Mapping) or not isinstance(suite, Mapping):
            out.update(status="incomplete", reason="the analysis has no usable strategy suite")
            return out
        out["as_of_utc"] = result.get("as_of_utc")
        out["snapshot_id"] = (result.get("inputs") or {}).get("snapshot_id")
        out["suite"] = suite
        try:
            out["coordination"] = coordinate(suite)  # recomputed, never trusted as supplied
        except Exception as exc:  # noqa: BLE001
            out.update(status="incomplete", reason=f"coordination failed ({type(exc).__name__})")
            return out
        out["status"] = "complete"
        out["reason"] = None
        final = (out["coordination"].get("final") or {}).get("state")
        preferred = out["coordination"].get("preferred")
        if final == AUTHORISING_STATE and preferred:
            try:
                out["re"] = self.risk.assess(
                    m["requested_symbol"], m["timeframe"], envelope, strategy_id=preferred
                )
            except Exception as exc:  # noqa: BLE001 - the candidate stays candidate-only
                out["re"] = None
                out["re_error"] = f"RE assessment failed ({type(exc).__name__})"
        else:
            out["re"] = None
            out["re_error"] = f"coordination state {final}"
        return out

    def _exposure(self) -> tuple[dict[str, Any], Any]:
        """One read-only exposure sample per cycle and the verified account server."""
        server = None
        try:
            summary = self.account.summary()
            if summary.get("status") == "LIVE":
                server = (summary.get("provenance") or {}).get("server")
        except Exception:  # noqa: BLE001 - identity unknown: exposure untrusted
            server = None
        try:
            day_start = trading_day_start(self._clock(), self.live_market.server_clock)
            payload = self.live_market.exposure_read(day_start)
            sample = {"status": "available", **payload, "sampled_at_utc": _iso(self._clock())}
        except MarketUnavailable as exc:
            sample = {"status": "unavailable", "reason": exc.code}
        except Exception as exc:  # noqa: BLE001
            sample = {"status": "unavailable", "reason": type(exc).__name__}
        return sample, server

    def _correlate(self, at: datetime) -> Callable[[str, str], Any] | None:
        """Read-only pairwise correlation estimates (the RE's own service); ``None`` when the
        risk service offers none (then every cross-pair correlation is unknown, never zero)."""
        service = getattr(self.risk, "correlation", None)
        if service is None or not callable(getattr(service, "pair", None)):
            return None

        def correlate(pair_a: str, pair_b: str) -> Any:
            try:
                return service.pair(pair_a, pair_b, at)
            except Exception:  # noqa: BLE001 - unavailable evidence: unknown, never zero
                return None

        return correlate

    def _run(self, members: list[dict[str, str]]) -> dict[str, Any]:
        """Every request is evaluated in full (fresh analyses, RE assessments, exposure sample,
        calendar snapshot and resolution). Idempotency is by outcome: the cycle id covers the
        analysis inputs *and* the decision-relevant outcome, so only an identical evaluation is
        a replay; any changed RE result, restriction, exposure, calendar or expiry is a new
        cycle (review H1/M1)."""
        instant = self._clock()
        rows = [self._member(m) for m in members]
        input_id = cycle_id(rows)
        sample, server = self._exposure()
        snapshot, calendar_error = (
            self.calendar.snapshot() if self.calendar else (None, "calendar not configured")
        )
        resolved_at = self._clock()
        # Phase 7: the approved M15 proposals are checked together against the same exposure
        # sample (lower-only verdicts applied to their RE results) before classification.
        rows, allocation = allocate(
            rows,
            sample,
            server,
            resolved_at,
            policy=getattr(self.risk, "policy", RISK_POLICY),
            correlate=self._correlate(resolved_at),
        )
        oset = build_opportunity_set(
            rows, sample, server, cycle_instant=instant, resolved_at=resolved_at
        )
        oset["allocation"] = allocation
        calendar = assess_calendar(
            snapshot, calendar_error, oset["opportunities"], instant=instant, now=resolved_at
        )
        for o in oset["opportunities"]:
            o["calendar"] = calendar["opportunities"].get(o["opportunity_id"])
        guard = self._guardrail_restrictions()
        decision = resolve(oset, calendar, instant=resolved_at, guardrails=guard)
        cid = outcome_cycle_id(input_id, oset, decision)
        oset["input_id"], oset["cycle_id"] = input_id, cid
        if cid in self._results:  # identical inputs and identical outcome: a replay
            stored = copy.deepcopy(self._results[cid])
            stored["idempotent_replay"] = True
            stored["journal"] = self._record(stored)
            self.last = stored
            return stored
        for o in oset["opportunities"]:
            o["final_decision_ref"] = cid
        previous = None
        if self.journal is not None:
            try:
                previous = self.journal.previous_state(oset["scope"])
            except (JournalError, sqlite3.Error):
                previous = None
        result = {
            "decision_cycle_version": DECISION_CYCLE_VERSION,
            "cycle_id": cid,
            "opportunity_set": oset,
            "calendar": calendar,
            "final_decision": decision,
            "transition": transition(previous, decision),
            "execution": "DISABLED",
            "note": "Read-only research and review support. REVIEW_MANUAL means a human may "
            "review an RE-approved proposal; Johanna places no order.",
            "idempotent_replay": False,
        }
        result = _json_safe(result)
        LOGGER.info(
            "decision cycle %s (%s): %s; reasons %s",
            cid,
            oset["scope"],
            decision["state"],
            ", ".join(r["code"] for r in decision["reasons"]) or "none",
        )
        result["journal"] = self._record(result)
        self._results[cid] = copy.deepcopy(result)
        while len(self._results) > _IDEMPOTENCY_CAPACITY:
            self._results.popitem(last=False)
        self.last = result
        return result
