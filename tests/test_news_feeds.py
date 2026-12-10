"""Johanna News (2026-12-09): owner-authorised RSS/Atom headlines. Fixtures only: no test here
reaches the network (every fetch is an injected fake)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from johanna.backend.application import news_service
from johanna.backend.workspace_services import NewsService
from johanna.domain.news import NewsService as NewsContract
from johanna.domain.news import UnimplementedNewsService
from johanna.infrastructure.config import AppConfig, ConfigurationError
from johanna.integrations.adapters.news_feeds import (
    CACHE_TTL,
    CATALOGUE,
    FeedError,
    FeedNewsService,
    parse_feed,
    topics_for,
)

FED, ECB = CATALOGUE["fed-press"], CATALOGUE["ecb-press"]
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _item(title, link=None, date=None):
    parts = [f"<title>{title}</title>"]
    if link:
        parts.append(f"<link>{link}</link>")
    if date:
        parts.append(f"<pubDate>{date}</pubDate>")
    return "<item>" + "".join(parts) + "</item>"


def _entry(title, link, updated):
    return f'<entry><title>{title}</title><link href="{link}"/><updated>{updated}</updated></entry>'


def _rss(*items):
    body = "".join(items)
    head = '<?xml version="1.0"?><rss version="2.0"><channel><title>F</title>'
    return f"{head}{body}</channel></rss>".encode()


FED_URL = "https://www.federalreserve.gov"
RSS = _rss(
    _item(
        "Federal Reserve issues FOMC statement on interest rates",
        f"{FED_URL}/a.htm",
        "Wed, 09 Dec 2026 10:00:00 GMT",
    ),
    _item("Speech by Governor on inflation", f"{FED_URL}/b.htm", "Tue, 08 Dec 2026 15:30:00 -0500"),
    _item("Undated item", f"{FED_URL}/c.htm"),
    _item("", None, "Wed, 09 Dec 2026 09:00:00 GMT"),
    _item("Bad link item", "javascript:alert(1)", "Wed, 09 Dec 2026 08:00:00 GMT"),
)
ATOM = (
    '<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>E</title>'
    + _entry(
        "ECB monetary policy decisions", "https://www.ecb.europa.eu/x.html", "2026-12-09T11:15:00Z"
    )
    + _entry("Naive time entry", "https://www.ecb.europa.eu/y.html", "2026-12-09T11:15:00")
    + "</feed>"
).encode()


def _fetcher(mapping):
    calls = []

    def fetch(url):
        calls.append(url)
        value = mapping[url]
        if isinstance(value, Exception):
            raise value
        return value

    fetch.calls = calls
    return fetch


# ------------------------------------------------------------------ parsing
def test_rss_items_keep_publisher_link_time_and_currency() -> None:
    items = parse_feed(RSS, FED)
    titles = [h.title for h in items]
    assert "Undated item" not in titles  # never given a guessed time
    assert "" not in titles
    first = next(h for h in items if h.title.startswith("Federal Reserve issues"))
    assert first.source == "Federal Reserve"
    assert first.url == "https://www.federalreserve.gov/a.htm"
    assert first.published_at_utc == datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    assert first.currencies == ("USD",)
    speech = next(h for h in items if h.title.startswith("Speech"))
    assert speech.published_at_utc == datetime(2026, 12, 8, 20, 30, tzinfo=UTC)  # converted to UTC
    bad = next(h for h in items if h.title == "Bad link item")
    assert bad.url is None  # only http(s) links are kept


def test_atom_entries_parse_and_naive_times_are_dropped() -> None:
    items = parse_feed(ATOM, ECB)
    assert [h.title for h in items] == ["ECB monetary policy decisions"]
    assert items[0].currencies == ("EUR",)


def test_dtd_entities_oversize_and_malformed_feeds_are_refused() -> None:
    bomb = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]>' + _rss(_item("&a;"))[21:]
    with pytest.raises(FeedError):
        parse_feed(bomb, FED)
    with pytest.raises(FeedError):
        parse_feed(b"<rss>" + b" " * 2_000_001 + b"</rss>", FED)
    with pytest.raises(FeedError):
        parse_feed(b"<rss><channel>", FED)


def test_topics_and_cross_currency_association() -> None:
    assert "Interest rates" in topics_for("FOMC statement on interest rates")
    assert "Inflation" in topics_for("Speech on inflation")
    items = parse_feed(
        _rss(_item("Fed comments on the yen and the euro", None, "Wed, 09 Dec 2026 10:00:00 GMT")),
        FED,
    )
    assert items[0].currencies == ("EUR", "JPY", "USD")


# ------------------------------------------------------------------ service
def test_service_satisfies_the_news_contract_and_is_lazy() -> None:
    fetch = _fetcher({})
    service = FeedNewsService(["fed-press"], enabled=True, fetch=fetch, clock=lambda: NOW)
    assert isinstance(service, NewsContract)
    service.start()
    assert fetch.calls == []  # nothing fetched until headlines are requested


def test_disabled_or_unauthorised_service_never_fetches() -> None:
    fetch = _fetcher({FED.url: RSS})
    off = FeedNewsService(["fed-press"], enabled=False, fetch=fetch, clock=lambda: NOW)
    none = FeedNewsService([], enabled=True, fetch=fetch, clock=lambda: NOW)
    assert off.latest() == [] and none.latest() == []
    assert fetch.calls == []
    assert "news_enabled" in off.reason() and "news_sources" in none.reason()
    assert off.status()["state"] == "disabled"


def test_unknown_source_ids_are_refused() -> None:
    with pytest.raises(ValueError):
        FeedNewsService(["made-up-feed"], enabled=True)


def test_one_failing_source_never_hides_the_others_and_is_reported() -> None:
    fetch = _fetcher({FED.url: OSError("down"), ECB.url: ATOM})
    service = FeedNewsService(
        ["fed-press", "ecb-press"], enabled=True, fetch=fetch, clock=lambda: NOW
    )
    items = service.latest()
    assert [h.source for h in items] == ["European Central Bank"]
    status = service.status()
    by_id = {s["id"]: s for s in status["sources"]}
    assert by_id["fed-press"]["state"] == "FAILED" and by_id["fed-press"]["last_success_at"] is None
    assert by_id["ecb-press"]["state"] == "OK"
    assert status["state"] == "degraded"


def test_all_sources_failing_is_an_error_not_empty_news() -> None:
    fetch = _fetcher({FED.url: OSError("down")})
    service = FeedNewsService(["fed-press"], enabled=True, fetch=fetch, clock=lambda: NOW)
    assert service.latest() == []
    assert service.status()["state"] == "error"


def test_cache_ttl_and_previous_items_survive_a_later_failure() -> None:
    clock = {"now": NOW}
    mapping = {FED.url: RSS}
    fetch = _fetcher(mapping)
    service = FeedNewsService(["fed-press"], enabled=True, fetch=fetch, clock=lambda: clock["now"])
    first = service.latest()
    service.latest()
    assert len(fetch.calls) == 1  # cached within the TTL
    clock["now"] = NOW + CACHE_TTL + timedelta(seconds=1)
    mapping[FED.url] = OSError("down")
    assert [h.headline_id for h in service.latest()] == [h.headline_id for h in first]
    state = service.status()["sources"][0]
    assert state["state"] == "FAILED" and state["last_success_at"] == NOW.isoformat()


def test_latest_orders_newest_first_dedupes_filters_and_limits() -> None:
    fetch = _fetcher({FED.url: RSS, ECB.url: ATOM})
    service = FeedNewsService(
        ["fed-press", "ecb-press", "fed-press"], enabled=True, fetch=fetch, clock=lambda: NOW
    )
    items = service.latest()
    times = [h.published_at_utc for h in items]
    assert times == sorted(times, reverse=True)
    assert len({h.headline_id for h in items}) == len(items)
    assert all("EUR" in h.currencies for h in service.latest(currencies=["EUR"]))
    assert len(service.latest(limit=1)) == 1


# ------------------------------------------------------------------ configuration
def test_shipped_configuration_authorises_no_source_and_keeps_news_off() -> None:
    config = AppConfig.load(environ={})
    assert config.integrations.news_enabled is False
    assert config.integrations.news_sources == ()
    assert isinstance(news_service(config), UnimplementedNewsService)


def test_news_sources_are_validated(tmp_path) -> None:
    path = tmp_path / "c.toml"
    path.write_text('[integrations]\nnews_sources = ["nope"]\n', encoding="utf-8")
    with pytest.raises(ConfigurationError):
        AppConfig.load(path, environ={})
    path.write_text('[integrations]\nnews_sources = "fed-press"\n', encoding="utf-8")
    with pytest.raises(ConfigurationError):
        AppConfig.load(path, environ={})
    path.write_text(
        '[integrations]\nnews_enabled = true\nnews_sources = ["fed-press", "fed-press"]\n',
        encoding="utf-8",
    )
    config = AppConfig.load(path, environ={})
    assert config.integrations.news_sources == ("fed-press",)
    assert isinstance(news_service(config), FeedNewsService)
    # Sources without the switch, or the switch without sources: still the refusing stub.
    assert isinstance(
        news_service(
            replace(config, integrations=replace(config.integrations, news_enabled=False))
        ),
        UnimplementedNewsService,
    )
    assert isinstance(
        news_service(replace(config, integrations=replace(config.integrations, news_sources=()))),
        UnimplementedNewsService,
    )


# ------------------------------------------------------------------ workspace view
def _view(feed):
    application = SimpleNamespace(
        calendar=None,
        preferences={"currency_pair_watchlist": ["EURUSD"]},
        services=SimpleNamespace(services=[feed] if feed else []),
    )
    account = SimpleNamespace(effective=lambda: {"fields": {}})
    return NewsService(application, account, lambda: NOW).view()


def test_view_reports_unavailable_with_the_reason_and_never_invents() -> None:
    view = _view(None)
    assert view["headlines"]["status"] == "UNAVAILABLE" and view["headlines"]["items"] == []
    off = _view(FeedNewsService(["fed-press"], enabled=False, fetch=_fetcher({})))
    assert "news_enabled" in off["headlines"]["reason"]


def test_view_serves_source_backed_headlines_with_relevance() -> None:
    feed = FeedNewsService(
        ["fed-press", "ecb-press"],
        enabled=True,
        fetch=_fetcher({FED.url: RSS, ECB.url: ATOM}),
        clock=lambda: NOW,
    )
    h = _view(feed)["headlines"]
    assert h["status"] == "AVAILABLE"
    item = next(i for i in h["items"] if i["publisher"] == "European Central Bank")
    assert item["url"].startswith("https://") and item["published_at_utc"].startswith(
        "2026-12-09T11:15"
    )
    assert item["relevant"] is True and item["category"] == "Central bank"
    assert {s["id"] for s in h["sources"]} == {"fed-press", "ecb-press"}


def test_view_reports_failed_when_every_source_fails() -> None:
    feed = FeedNewsService(
        ["fed-press"], enabled=True, fetch=_fetcher({FED.url: OSError("x")}), clock=lambda: NOW
    )
    h = _view(feed)["headlines"]
    assert h["status"] == "FAILED" and h["items"] == []


def test_news_module_has_no_decision_authority() -> None:
    import inspect

    from johanna.integrations.adapters import news_feeds

    source = inspect.getsource(news_feeds)
    for forbidden in ("risk.assess", "order_send", "RiskEngine", "decision_cycle", "execution"):
        assert forbidden not in source.split('"""', 2)[2], forbidden


# ------------------------------------------------------------------ AI context
def _news_block(status="AVAILABLE"):
    item = {
        "title": "ECB monetary policy decisions",
        "publisher": "European Central Bank",
        "published_at_utc": "2026-12-09T11:15:00+00:00",
        "currencies": ["EUR"],
        "url": "https://www.ecb.europa.eu/x.html",
        "category": "Central bank",
    }
    return {
        "status": status,
        "reason": "switched off",
        "items": [item] if status == "AVAILABLE" else [],
    }


def test_headline_context_items_carry_provenance_and_respect_currencies() -> None:
    from johanna.intelligence.ai.context import headline_items

    items, absent = headline_items({"headlines": _news_block()}, ("EUR", "USD"))
    assert absent is None and items[0]["ref"] == "headline:1"
    assert items[0]["kind"] == "news_headline" and items[0]["source"] == "European Central Bank"
    assert set(items[0]["data"]) == {"title", "publisher", "published_at_utc", "currencies", "url"}
    none, reason = headline_items({"headlines": _news_block()}, ("GBP", "JPY"))
    assert none == [] and "none for these currencies" in reason
    off, reason = headline_items({"headlines": _news_block("UNAVAILABLE")})
    assert off == [] and "switched off" in reason
    missing, reason = headline_items(None)
    assert missing == [] and "no verified headline provider" in reason
