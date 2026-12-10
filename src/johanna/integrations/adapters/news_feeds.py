"""Source-backed news headlines from public RSS/Atom feeds (standard library only).

2026-12-09. Nothing here is enabled by default. A feed is fetched only when BOTH
``integrations.news_enabled = true`` AND its id is listed in ``integrations.news_sources`` by
the owner (per-source authorisation). The catalogue below lists candidate official sources; an
entry in it is NOT an authorisation, and its URL must be verified by the owner before use.

Rules: headlines are never invented, summarised into facts, or used as trading signals. Each
item keeps its publisher, original link and publication time. A failed source is reported as
failed (never as "no news"), and one source failing never hides the others. News context can
inform explanations; it never overrides the Risk Engine.
"""

from __future__ import annotations

import hashlib
import re
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.request import Request, urlopen

from johanna.domain.news import Headline

MAX_FEED_BYTES = 2_000_000
CACHE_TTL = timedelta(minutes=15)
FETCH_TIMEOUT_SECONDS = 10
USER_AGENT = "Johanna-News/0.1 (feed reader)"


@dataclass(frozen=True)
class FeedSource:
    source_id: str
    publisher: str
    url: str
    category: str
    currencies: tuple[str, ...]


# Candidate official, free, public feeds. Listing here authorises nothing (see module doc).
CATALOGUE: dict[str, FeedSource] = {
    s.source_id: s
    for s in (
        FeedSource(
            "fed-press",
            "Federal Reserve",
            "https://www.federalreserve.gov/feeds/press_all.xml",
            "Central bank",
            ("USD",),
        ),
        FeedSource(
            "ecb-press",
            "European Central Bank",
            "https://www.ecb.europa.eu/rss/press.html",
            "Central bank",
            ("EUR",),
        ),
        FeedSource(
            "boe-news",
            "Bank of England",
            "https://www.bankofengland.co.uk/rss/news",
            "Central bank",
            ("GBP",),
        ),
        FeedSource(
            "boj-whatsnew",
            "Bank of Japan",
            "https://www.boj.or.jp/en/rss/whatsnew.xml",
            "Central bank",
            ("JPY",),
        ),
    )
}

_CURRENCY_WORDS = {
    "USD": r"\b(usd|dollar|federal reserve|fomc|u\.s\.)\b",
    "EUR": r"\b(eur|euro|euro area|eurozone|ecb)\b",
    "GBP": r"\b(gbp|sterling|pound|bank of england|uk)\b",
    "JPY": r"\b(jpy|yen|bank of japan|boj|japan)\b",
}
_TOPICS = (
    ("Interest rates", r"\b(rate|rates|monetary policy|policy decision|fomc|mpc)\b"),
    ("Inflation", r"\b(inflation|cpi|prices)\b"),
    ("Employment", r"\b(employment|jobs|labou?r|payrolls|unemployment)\b"),
    ("Growth", r"\b(gdp|growth|output|recession)\b"),
    ("Speech", r"\b(speech|remarks|testimony|interview)\b"),
)
_ATOM = "{http://www.w3.org/2005/Atom}"


class FeedError(Exception):
    pass


def _published(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        value = parsedate_to_datetime(text)  # RSS (RFC 822)
    except (TypeError, ValueError):
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom (RFC 3339)
        except ValueError:
            return None
    if value.tzinfo is None:
        return None  # no timezone: the instant is ambiguous, so the item is dropped
    return value.astimezone(UTC)


def currencies_for(source: FeedSource, title: str) -> tuple[str, ...]:
    lowered = title.lower()
    found = set(source.currencies)
    found.update(c for c, pattern in _CURRENCY_WORDS.items() if re.search(pattern, lowered))
    return tuple(sorted(found))


def topics_for(title: str) -> tuple[str, ...]:
    lowered = title.lower()
    return tuple(name for name, pattern in _TOPICS if re.search(pattern, lowered))


def parse_feed(data: bytes, source: FeedSource) -> list[Headline]:
    """Parse RSS 2.0 or Atom. Refuses oversized documents and any DTD/entity declaration."""
    if len(data) > MAX_FEED_BYTES:
        raise FeedError("feed larger than the size limit")
    head = data[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in data.upper():
        raise FeedError("feed declares a DTD or entities; refused")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FeedError(f"feed is not well-formed XML ({exc})") from None
    items: list[tuple[str, str | None, str | None]] = []
    for item in root.iter("item"):  # RSS
        items.append(
            (item.findtext("title") or "", item.findtext("link"), item.findtext("pubDate"))
        )
    for entry in root.iter(f"{_ATOM}entry"):  # Atom
        link = entry.find(f"{_ATOM}link")
        items.append(
            (
                entry.findtext(f"{_ATOM}title") or "",
                link.get("href") if link is not None else None,
                entry.findtext(f"{_ATOM}updated") or entry.findtext(f"{_ATOM}published"),
            )
        )
    headlines = []
    for title, link, published in items:
        title = " ".join(title.split())
        at = _published(published)
        if not title or at is None:
            continue  # untitled or undated items are dropped, never given a guessed time
        url = (link or "").strip() or None
        if url and not url.startswith(("https://", "http://")):
            url = None
        digest = hashlib.sha256(f"{source.source_id}|{url}|{title}".encode()).hexdigest()[:16]
        headlines.append(
            Headline(digest, title, source.publisher, at, url, currencies_for(source, title))
        )
    return headlines


def fetch_url(url: str) -> bytes:
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml",
        },
    )
    with urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:  # noqa: S310 - https catalogue URLs only
        data = response.read(MAX_FEED_BYTES + 1)
    return bytes(data)


class FeedNewsService:
    """``johanna.domain.news.NewsService`` over the owner-authorised feeds."""

    name = "news"

    def __init__(
        self,
        source_ids: Sequence[str],
        *,
        enabled: bool,
        fetch: Callable[[str], bytes] = fetch_url,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        unknown = [s for s in source_ids if s not in CATALOGUE]
        if unknown:
            raise ValueError(f"unknown news source(s): {', '.join(unknown)}")
        self.sources = [CATALOGUE[s] for s in dict.fromkeys(source_ids)]
        self.enabled = enabled
        self._fetch, self._clock = fetch, clock
        self._lock = threading.Lock()
        self._items: dict[str, list[Headline]] = {}
        self._state: dict[str, dict[str, Any]] = {}
        self._loaded_at: datetime | None = None

    def start(self) -> None:  # fetching is lazy: nothing runs in the background
        return None

    def stop(self) -> None:
        return None

    @property
    def active(self) -> bool:
        return self.enabled and bool(self.sources)

    def reason(self) -> str | None:
        if not self.enabled:
            return "News is switched off in this installation (integrations.news_enabled = false)."
        if not self.sources:
            return "No news source has been authorised (integrations.news_sources is empty)."
        return None

    def refresh(self, *, force: bool = False) -> None:
        if not self.active:
            return
        now = self._clock()
        with self._lock:
            if not force and self._loaded_at and now - self._loaded_at < CACHE_TTL:
                return
            for source in self.sources:
                try:
                    items = parse_feed(self._fetch(source.url), source)
                except Exception as exc:  # noqa: BLE001 - isolate each source
                    previous = self._state.get(source.source_id, {})
                    self._state[source.source_id] = {
                        "state": "FAILED",
                        "error": type(exc).__name__ if not isinstance(exc, FeedError) else str(exc),
                        "checked_at": now.isoformat(),
                        "last_success_at": previous.get("last_success_at"),
                    }
                    continue  # previously fetched items stay, marked by last_success_at
                self._items[source.source_id] = items
                self._state[source.source_id] = {
                    "state": "OK",
                    "error": None,
                    "checked_at": now.isoformat(),
                    "last_success_at": now.isoformat(),
                    "items": len(items),
                }
            self._loaded_at = now

    def status(self) -> dict[str, object]:
        states = [self._state.get(s.source_id, {}).get("state") for s in self.sources]
        if not self.active:
            service_state = "disabled"
        elif states and all(s == "FAILED" for s in states):
            service_state = "error"
        elif "FAILED" in states:
            service_state = "degraded"
        else:
            service_state = "running"
        return {
            "name": self.name,
            "implemented": True,
            "contract": "johanna.domain.news.NewsService",
            "state": service_state,
            "enabled": self.enabled,
            "active": self.active,
            "reason": self.reason(),
            "cache_minutes": int(CACHE_TTL.total_seconds() // 60),
            "sources": [
                {
                    "id": s.source_id,
                    "publisher": s.publisher,
                    "category": s.category,
                    "currencies": list(s.currencies),
                    **self._state.get(s.source_id, {"state": "NOT_CHECKED"}),
                }
                for s in self.sources
            ],
        }

    def latest(self, *, limit: int = 20, currencies: Sequence[str] = ()) -> list[Headline]:
        self.refresh()
        wanted = set(currencies)
        with self._lock:
            pool = [h for items in self._items.values() for h in items]
        seen, out = set(), []
        for h in sorted(pool, key=lambda h: h.published_at_utc, reverse=True):
            if h.headline_id in seen or (wanted and not wanted.intersection(h.currencies)):
                continue
            seen.add(h.headline_id)
            out.append(h)
        return out[: max(0, limit)]
