"""Trader workspace services: Notebook, Sanctuary, Academy, News, Edge and Johanna Intelligence.

All of them are user features: they are available in every operating mode and to every signed-in
account (each user's notebook, routine and course progress are their own). None of them can
place, modify or close an order, and none calls an external or paid service. Inputs are validated
here; the browser is never trusted.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from johanna.content import academy
from johanna.intelligence.edge import edge_report
from johanna.intelligence.explainer import briefing, explain, suggestions
from johanna.persistence.accounts import User
from johanna.persistence.trading_config import active_policy
from johanna.persistence.workspace_store import WorkspaceStore, WorkspaceStoreError

LOGGER = logging.getLogger("johanna.workspace")
_SYMBOL = re.compile(r"[A-Za-z0-9._-]{3,20}")
_TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
NOTE_KINDS = ("NOTE", "TRADE_PLAN", "REVIEW")
NOTE_STATUSES = ("OPEN", "ACTIVE", "DONE", "ARCHIVED")
PLAN_FIELDS = ("entry", "stop_loss", "take_profit", "risk_pct")
LINK_KINDS = ("opportunity_id", "trade_id", "plan_id", "decision_id")
DEFAULT_ROUTINE = (
    {"id": "rest", "label": "Rested and focused (no trading when tired or upset)"},
    {"id": "news", "label": "Checked News for high-impact events on my instruments"},
    {"id": "levels", "label": "Marked key levels on the higher timeframe"},
    {"id": "risk", "label": "Confirmed risk per trade and today's loss limit"},
    {"id": "plan", "label": "Wrote a plan in Notebook before any entry"},
)
CURRENCIES_OF = {  # base/quote of the supported pairs (event relevance)
    "EURUSD": ("EUR", "USD"),
    "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"),
    "AUDUSD": ("AUD", "USD"),
    "USDCAD": ("USD", "CAD"),
    "USDCHF": ("USD", "CHF"),
    "NZDUSD": ("NZD", "USD"),
    "EURGBP": ("EUR", "GBP"),
    "EURJPY": ("EUR", "JPY"),
    "GBPJPY": ("GBP", "JPY"),
}


class WorkspaceError(Exception):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status, self.message = code, status, message


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _text(value: Any, name: str, *, limit: int, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise WorkspaceError("invalid_field", 400, f"{name} is required")
        return None
    if not isinstance(value, str):
        raise WorkspaceError("invalid_field", 400, f"{name} must be text")
    text = value.strip()
    if required and not text:
        raise WorkspaceError("invalid_field", 400, f"{name} is required")
    if len(text) > limit:
        raise WorkspaceError("invalid_field", 400, f"{name}: at most {limit} characters")
    return text or None


def _number(value: Any, name: str) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise WorkspaceError("invalid_field", 400, f"{name} must be a number")
    if value != value or value <= 0:  # NaN or non-positive
        raise WorkspaceError("invalid_field", 400, f"{name} must be a positive number")
    return float(value)


def canonical_pair(symbol: str) -> str:
    """EURUSDc / EURUSD.m -> EURUSD (display and relevance only; never sent to a broker)."""
    letters = re.sub(r"[^A-Za-z]", "", symbol or "").upper()
    return letters[:6] if len(letters) >= 6 else letters


# ====================================================================== notebook
class NotebookService:
    def __init__(self, store: WorkspaceStore, clock: Callable[[], datetime]) -> None:
        self.store, self._clock = store, clock

    def _validate(self, body: dict[str, Any], *, partial: bool) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if not partial or "kind" in body:
            kind = body.get("kind", "NOTE")
            if kind not in NOTE_KINDS:
                raise WorkspaceError("invalid_field", 400, f"kind: one of {', '.join(NOTE_KINDS)}")
            out["kind"] = kind
        if not partial or "title" in body:
            out["title"] = _text(body.get("title"), "title", limit=160, required=True)
        if not partial or "body" in body:
            out["body"] = _text(body.get("body"), "body", limit=20_000) or ""
        if "symbol" in body:
            symbol = _text(body.get("symbol"), "symbol", limit=20)
            if symbol and not _SYMBOL.fullmatch(symbol):
                raise WorkspaceError("invalid_field", 400, "symbol: 3-20 letters/digits")
            out["symbol"] = symbol.upper() if symbol else None
        if "timeframe" in body:
            tf = body.get("timeframe") or None
            if tf is not None and tf not in _TIMEFRAMES:
                raise WorkspaceError("invalid_field", 400, "timeframe: M1 to D1")
            out["timeframe"] = tf
        if "direction" in body:
            direction = body.get("direction") or None
            if direction is not None and direction not in ("BUY", "SELL"):
                raise WorkspaceError("invalid_field", 400, "direction: BUY or SELL")
            out["direction"] = direction
        if "plan" in body:
            plan = body.get("plan") or {}
            if not isinstance(plan, dict) or set(plan) - set(PLAN_FIELDS) - {
                "condition",
                "invalidation",
            }:
                raise WorkspaceError(
                    "invalid_field",
                    400,
                    "plan: entry, stop_loss, take_profit, risk_pct, condition, invalidation",
                )
            clean = {k: _number(plan.get(k), f"plan.{k}") for k in PLAN_FIELDS}
            clean["condition"] = _text(plan.get("condition"), "plan.condition", limit=500)
            clean["invalidation"] = _text(plan.get("invalidation"), "plan.invalidation", limit=500)
            if clean["risk_pct"] is not None and clean["risk_pct"] > 10:
                raise WorkspaceError("invalid_field", 400, "plan.risk_pct: at most 10")
            out["plan"] = clean
        if "links" in body:
            links = body.get("links") or {}
            if not isinstance(links, dict) or set(links) - set(LINK_KINDS):
                raise WorkspaceError("invalid_field", 400, f"links: {', '.join(LINK_KINDS)}")
            clean_links = {}
            for key, value in links.items():
                if value in (None, ""):
                    continue
                if not isinstance(value, str) or not _ID.fullmatch(value):
                    raise WorkspaceError("invalid_field", 400, f"links.{key}: an identifier")
                clean_links[key] = value
            out["links"] = clean_links
        if "tags" in body:
            tags = body.get("tags") or []
            if not isinstance(tags, list) or len(tags) > 12:
                raise WorkspaceError("invalid_field", 400, "tags: up to 12")
            out["tags"] = sorted({_text(t, "tag", limit=32, required=True).lower() for t in tags})
        if "status" in body:
            if body["status"] not in NOTE_STATUSES:
                raise WorkspaceError(
                    "invalid_field", 400, f"status: one of {', '.join(NOTE_STATUSES)}"
                )
            out["status"] = body["status"]
        return out

    @staticmethod
    def plan_metrics(note: dict[str, Any]) -> dict[str, Any] | None:
        """Reward-to-risk from the plan's own prices (no market data, nothing invented)."""
        plan = note.get("plan") or {}
        entry, stop, target = plan.get("entry"), plan.get("stop_loss"), plan.get("take_profit")
        if None in (entry, stop, target) or note.get("direction") not in ("BUY", "SELL"):
            return None
        risk = entry - stop if note["direction"] == "BUY" else stop - entry
        reward = target - entry if note["direction"] == "BUY" else entry - target
        if risk <= 0 or reward <= 0:
            return {
                "valid": False,
                "reason": "stop and target must be on opposite sides of the "
                "entry for this direction",
            }
        return {"valid": True, "reward_risk": round(reward / risk, 2)}

    def _present(self, note: dict[str, Any]) -> dict[str, Any]:
        return {**note, "metrics": self.plan_metrics(note)}

    def list(self, user: User, kind: str | None = None) -> list[dict[str, Any]]:
        if kind is not None and kind not in NOTE_KINDS:
            raise WorkspaceError("invalid_filter", 400, "kind filter")
        return [self._present(n) for n in self.store.notes(user.id, kind=kind)]

    def create(self, user: User, body: dict[str, Any]) -> dict[str, Any]:
        values = self._validate(body, partial=False)
        if values["kind"] == "TRADE_PLAN" and "symbol" not in values:
            raise WorkspaceError("invalid_field", 400, "a trade plan needs a symbol")
        note = self.store.create_note(user.id, values, _iso(self._clock()))
        metrics = self.plan_metrics(note)
        if metrics and not metrics["valid"]:
            self.store.delete_note(user.id, note["id"])
            raise WorkspaceError("invalid_plan", 400, metrics["reason"])
        return self._present(note)

    def update(self, user: User, note_id: str, body: dict[str, Any]) -> dict[str, Any]:
        expected = body.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise WorkspaceError("invalid_body", 400, "expected_version (integer) is required")
        values = self._validate(
            {k: v for k, v in body.items() if k != "expected_version"}, partial=True
        )
        current = self.store.note(user.id, note_id)
        if current is None:
            raise WorkspaceError("not_found", 404, "No such note.")
        metrics = self.plan_metrics({**current, **values})
        if metrics and not metrics["valid"]:
            raise WorkspaceError("invalid_plan", 400, metrics["reason"])
        try:
            note = self.store.update_note(
                user.id, note_id, values, expected_version=expected, at=_iso(self._clock())
            )
        except WorkspaceStoreError as exc:
            raise WorkspaceError("version_conflict", 409, str(exc)) from None
        return self._present(note)

    def delete(self, user: User, note_id: str) -> None:
        if not self.store.delete_note(user.id, note_id):
            raise WorkspaceError("not_found", 404, "No such note.")


# ====================================================================== sanctuary
class SanctuaryService:
    def __init__(self, store: WorkspaceStore, clock: Callable[[], datetime]) -> None:
        self.store, self._clock = store, clock

    def _routine(self, user: User) -> list[dict[str, Any]]:
        return self.store.routine(user.id) or [dict(item) for item in DEFAULT_ROUTINE]

    def view(self, user: User) -> dict[str, Any]:
        entries = self.store.sanctuary_entries(user.id, 120)
        today = self._clock().astimezone(UTC).date().isoformat()
        routine = self._routine(user)
        return {
            "routine": routine,
            "today": next((e for e in entries if e["day"] == today), None),
            "today_date": today,
            "entries": entries[:30],
            "stats": self.stats(entries, routine),
        }

    def stats(self, entries: list[dict[str, Any]], routine: list[dict[str, Any]]) -> dict:
        ids = {item["id"] for item in routine}

        def complete(entry: dict[str, Any]) -> bool:
            checked = {k for k, v in (entry.get("checklist") or {}).items() if v}
            return bool(ids) and ids <= checked

        by_day = {e["day"]: e for e in entries}
        streak = 0
        day = self._clock().astimezone(UTC).date()
        if day.isoformat() not in by_day or not complete(by_day[day.isoformat()]):
            day -= timedelta(days=1)  # today not finished yet does not break the streak
        while day.isoformat() in by_day and complete(by_day[day.isoformat()]):
            streak += 1
            day -= timedelta(days=1)
        recent = [
            e
            for e in entries
            if date.fromisoformat(e["day"])
            >= self._clock().astimezone(UTC).date() - timedelta(days=29)
        ]
        moods = [e["mood"] for e in recent if isinstance(e.get("mood"), int)]
        return {
            "streak_days": streak,
            "check_ins_30d": len(recent),
            "complete_days_30d": sum(1 for e in recent if complete(e)),
            "average_mood_30d": round(sum(moods) / len(moods), 2) if moods else None,
        }

    def put_routine(self, user: User, body: dict[str, Any]) -> dict[str, Any]:
        items = body.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 12:
            raise WorkspaceError("invalid_field", 400, "items: 1 to 12 checklist items")
        clean, seen = [], set()
        for index, item in enumerate(items):
            label = _text(
                (item or {}).get("label") if isinstance(item, dict) else None,
                f"items[{index}].label",
                limit=120,
                required=True,
            )
            item_id = (item.get("id") if isinstance(item.get("id"), str) else "") or f"i{index}"
            item_id = re.sub(r"[^a-z0-9_-]", "", item_id.lower())[:32] or f"i{index}"
            while item_id in seen:
                item_id += "x"
            seen.add(item_id)
            clean.append({"id": item_id, "label": label})
        self.store.put_routine(user.id, clean, _iso(self._clock()))
        return self.view(user)

    def check_in(self, user: User, body: dict[str, Any]) -> dict[str, Any]:
        today = self._clock().astimezone(UTC).date()
        day_text = body.get("day") or today.isoformat()
        try:
            day = date.fromisoformat(day_text)
        except (TypeError, ValueError):
            raise WorkspaceError("invalid_field", 400, "day: YYYY-MM-DD") from None
        if day > today or day < today - timedelta(days=7):
            raise WorkspaceError("invalid_field", 400, "day: today or within the last 7 days")
        routine_ids = {item["id"] for item in self._routine(user)}
        checklist = body.get("checklist") or {}
        if not isinstance(checklist, dict) or set(checklist) - routine_ids:
            raise WorkspaceError("invalid_field", 400, "checklist: routine item ids only")
        mood = body.get("mood")
        if mood is not None and (isinstance(mood, bool) or mood not in (1, 2, 3, 4, 5)):
            raise WorkspaceError("invalid_field", 400, "mood: 1 to 5")
        values = {
            "checklist": {k: bool(v) for k, v in checklist.items()},
            "mood": mood,
            "focus": _text(body.get("focus"), "focus", limit=300),
            "reflection": _text(body.get("reflection"), "reflection", limit=4000),
        }
        self.store.put_sanctuary_entry(user.id, day.isoformat(), values, _iso(self._clock()))
        return self.view(user)


# ====================================================================== academy
class AcademyService:
    def __init__(self, store: WorkspaceStore, clock: Callable[[], datetime]) -> None:
        self.store, self._clock = store, clock

    def catalogue(self, user: User) -> dict[str, Any]:
        return academy.catalogue(self.store.academy_progress(user.id))

    def lesson(self, user: User, lesson_id: str) -> dict[str, Any]:
        progress = self.store.academy_progress(user.id)
        detail = academy.lesson_detail(lesson_id, progress)
        if detail is None:
            raise WorkspaceError("not_found", 404, "No such lesson.")
        if detail["unlocked"] and lesson_id not in progress:
            self.store.put_academy_progress(
                user.id, lesson_id, "STARTED", None, _iso(self._clock())
            )
            detail["status"] = "STARTED"
        return detail

    def submit(self, user: User, lesson_id: str, body: dict[str, Any]) -> dict[str, Any]:
        progress = self.store.academy_progress(user.id)
        if academy.lesson(lesson_id) is None:
            raise WorkspaceError("not_found", 404, "No such lesson.")
        if not academy.unlocked(lesson_id, progress):
            raise WorkspaceError("locked", 409, "Complete the earlier modules first.")
        try:
            result = academy.grade(lesson_id, body.get("answers"))
        except ValueError as exc:
            raise WorkspaceError("invalid_answers", 400, str(exc)) from None
        self.store.put_academy_progress(
            user.id,
            lesson_id,
            "COMPLETED" if result["passed"] else "STARTED",
            result["score"],
            _iso(self._clock()),
        )
        result["catalogue"] = self.catalogue(user)
        return result


# ====================================================================== news
class NewsService:
    """Economic calendar and event risk for the configured instruments' currencies.

    Headlines need a news provider; none is configured in this installation (the earlier
    provider integrations are disabled or paid), so headlines are reported as unavailable --
    never fabricated."""

    def __init__(
        self, application: Any, account_config: Any, clock: Callable[[], datetime]
    ) -> None:
        self.application, self.account_config, self._clock = application, account_config, clock

    def instruments(self) -> list[str]:
        effective = self.account_config.effective()
        rows = (effective.get("fields", {}).get("instruments", {}) or {}).get(
            "instrument_status"
        ) or []
        symbols = [r.get("symbol") for r in rows if r.get("symbol")]
        if not symbols:
            prefs = getattr(self.application, "preferences", {}) or {}
            symbols = list(prefs.get("currency_pair_watchlist") or [])
        return symbols

    def view(self) -> dict[str, Any]:
        now = self._clock()
        calendar = getattr(self.application, "calendar", None)
        try:
            events, error = calendar.events() if calendar else ([], "calendar not configured")
            status = calendar.status() if calendar else {"state": "not_configured"}
        except Exception as exc:  # noqa: BLE001
            events, error, status = [], type(exc).__name__, {"state": "error"}
        symbols = self.instruments()
        currencies = sorted({c for s in symbols for c in CURRENCIES_OF.get(canonical_pair(s), ())})
        upcoming, recent = [], []
        for event in events:
            try:
                at = datetime.fromisoformat(str(event["scheduled_at_utc"]).replace("Z", "+00:00"))
            except (KeyError, ValueError):
                continue
            relevant = event.get("currency") in currencies
            row = {
                **event,
                "relevant": relevant,
                "affects": [
                    s
                    for s in symbols
                    if event.get("currency") in CURRENCIES_OF.get(canonical_pair(s), ())
                ],
                "minutes_away": round((at - now).total_seconds() / 60),
            }
            (upcoming if at >= now else recent).append(row)
        upcoming.sort(key=lambda e: e["scheduled_at_utc"])
        recent.sort(key=lambda e: e["scheduled_at_utc"], reverse=True)
        soon = [
            e
            for e in upcoming
            if e["relevant"] and e.get("impact") == "high" and e["minutes_away"] <= 120
        ]
        freshness = status.get("freshness")
        if freshness != "fresh":
            state_text = {
                "stale": "out of date",
                "no_snapshot": "not downloaded yet",
                "missing": "not downloaded yet",
            }.get(str(freshness), "unavailable")
            risk = {
                "level": "UNKNOWN",
                "detail": f"The economic calendar is {state_text}, so event risk cannot be "
                "assessed. Check another source before trading.",
            }
        elif soon:
            risk = {
                "level": "ELEVATED",
                "detail": f"{len(soon)} high-impact event(s) for your instruments within two "
                "hours. Spreads may widen and price may gap through stops.",
            }
        else:
            risk = {
                "level": "NORMAL",
                "detail": "No high-impact event for your instruments in the next two hours.",
            }
        return {
            "generated_at": _iso(now),
            "instruments": symbols,
            "currencies": currencies,
            "event_risk": risk,
            "upcoming": [e for e in upcoming if e["relevant"]][:40],
            "upcoming_other": [e for e in upcoming if not e["relevant"]][:40],
            "recent": [e for e in recent if e["relevant"]][:20],
            "calendar": {
                "state": status.get("state"),
                "freshness": freshness,
                "retrieved_at_utc": status.get("snapshot_retrieved_at_utc"),
                "source": status.get("snapshot_source"),
                "error": error,
                # provider status (2026-12-10): how the calendar is kept up to date
                "refresh_state": status.get("state"),
                "last_attempt_utc": status.get("collector_last_attempt_utc"),
                "refresh_failed": status.get("collector_status") == "error",
                "max_age_hours": round(int(status.get("max_age_seconds") or 0) / 3600, 1),
            },
            "headlines": self.headlines(currencies),
        }

    def retry_calendar(self) -> dict[str, Any]:
        calendar = getattr(self.application, "calendar", None)
        if calendar is None or not hasattr(calendar, "retry_refresh"):
            raise WorkspaceError(
                "calendar_unavailable", 503, "The calendar service is unavailable."
            )
        return calendar.retry_refresh()

    def _feed(self) -> Any:
        manager = getattr(self.application, "services", None)
        for service in getattr(manager, "services", ()) or ():
            if getattr(service, "name", None) == "news" and hasattr(service, "refresh"):
                return service
        return None

    def headlines(self, currencies: list[str], limit: int = 60) -> dict[str, Any]:
        """Source-backed headlines from the owner-authorised feeds, or UNAVAILABLE with the
        reason. Never invented; a failed source is reported, not shown as "no news"."""
        feed = self._feed()
        if feed is None or not feed.active:
            return {
                "status": "UNAVAILABLE",
                "reason": (feed.reason() if feed is not None else None)
                or "No headline source is enabled in this installation. Headlines are never "
                "invented; the calendar above is the event source.",
                "sources": [],
                "items": [],
            }
        try:
            items = feed.latest(limit=limit)
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "UNAVAILABLE",
                "reason": f"News sources could not be read ({type(exc).__name__}).",
                "sources": [],
                "items": [],
            }
        status = feed.status()
        from johanna.integrations.adapters.news_feeds import CATALOGUE, topics_for

        category = {s.publisher: s.category for s in CATALOGUE.values()}
        rows = [
            {
                "id": h.headline_id,
                "title": h.title,
                "publisher": h.source,
                "url": h.url,
                "published_at_utc": _iso(h.published_at_utc),
                "currencies": list(h.currencies),
                "relevant": bool(set(h.currencies) & set(currencies)),
                "category": category.get(h.source, "News"),
                "topics": list(topics_for(h.title)),
            }
            for h in items
        ]
        failed = [s for s in status["sources"] if s.get("state") == "FAILED"]
        all_failed = bool(failed) and len(failed) == len(status["sources"])
        if rows:
            state, reason = "AVAILABLE", None
        elif all_failed:
            state, reason = "FAILED", "Every authorised news source failed to load."
        else:
            state, reason = "EMPTY", "The authorised sources returned no dated headlines."
        return {
            "status": state,
            "reason": reason,
            "sources": status["sources"],
            "cache_minutes": status.get("cache_minutes"),
            "items": rows,
        }


# ====================================================================== edge
class EdgeService:
    def __init__(self, application: Any) -> None:
        self.application = application

    def trades(self) -> list[dict[str, Any]]:
        logbook = getattr(self.application, "trades", None)
        if logbook is None:
            return []
        trades: list[dict[str, Any]] = []
        cursor = None
        try:
            for _ in range(10):  # up to 1000 most recent trades (pages of 100)
                page = logbook.list(limit=100, cursor=cursor)
                trades.extend(page.get("trades") or [])
                cursor = page.get("next_cursor")
                if not cursor:
                    break
                cursor = int(cursor)
        except Exception as exc:  # noqa: BLE001 - journal unavailable is a state
            LOGGER.info("logbook unavailable for edge (%s)", type(exc).__name__)
            return trades
        return trades

    def report(self) -> dict[str, Any]:
        return edge_report(self.trades())


# ====================================================================== intelligence
class IntelligenceService:
    def __init__(
        self,
        application: Any,
        control: Any,
        account_config: Any,
        news: NewsService,
        edge: EdgeService,
        clock: Callable[[], datetime],
    ) -> None:
        self.application, self.control, self.account_config = application, control, account_config
        self.news, self.edge, self._clock = news, edge, clock

    def evidence(self, role: str = "TRADER") -> dict[str, Any]:
        """Evidence the given role may read (the role comes from the server-side session)."""

        def safe(fn, default=None):
            try:
                return fn()
            except Exception as exc:  # noqa: BLE001 - missing evidence is reported as missing
                LOGGER.info("evidence unavailable (%s)", type(exc).__name__)
                return default

        policy = safe(active_policy, {}) or {}
        guardrails = (
            [
                {
                    "label": "Risk per trade",
                    "value": f"{policy.get('risk_per_trade_pct')}%",
                    "state": "enforced",
                },
                {
                    "label": "Daily risk limit",
                    "value": f"{policy.get('daily_risk_limit_pct')}%",
                    "state": "enforced",
                },
                {
                    "label": "Minimum reward-to-risk",
                    "value": policy.get("min_reward_risk"),
                    "state": "enforced",
                },
                {
                    "label": "Maximum open positions",
                    "value": policy.get("max_open_positions"),
                    "state": "enforced",
                },
            ]
            if policy
            else []
        )
        decisions = safe(lambda: self.application.decisions.list(limit=5).get("decisions"), [])
        return {
            "control": safe(self.control.state, {}),
            "scan": getattr(self.control, "last_scan", None),
            "plans": safe(lambda: self.control.plans(), []),
            "account": safe(self.account_config.effective, {}),
            # cost readiness is administrator-only data (GET /api/costs/readiness)
            "cost": safe(self.application.cost_readiness, {})
            if role == "ADMINISTRATOR"
            else {"restricted": True},
            "guardrails": guardrails,
            "decisions": decisions or [],
            "news": safe(self.news.view, {}),
            "edge": safe(self.edge.report, {}),
        }

    def ask(self, body: dict[str, Any], role: str = "TRADER") -> dict[str, Any]:
        question = body.get("question")
        if question is not None and not isinstance(question, str):
            raise WorkspaceError("invalid_field", 400, "question must be text")
        topic = body.get("topic")
        if topic is not None and not isinstance(topic, str):
            raise WorkspaceError("invalid_field", 400, "topic must be text")
        return explain(question, self.evidence(role), now=self._clock(), topic=topic)

    def briefing(self, role: str = "TRADER") -> dict[str, Any]:
        return {
            "answers": briefing(self.evidence(role), now=self._clock()),
            "suggestions": suggestions(),
        }
