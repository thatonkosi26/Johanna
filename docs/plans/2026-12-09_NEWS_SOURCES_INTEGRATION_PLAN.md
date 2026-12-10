# Johanna News: headline sources integration plan and approval request

Date: 2026-12-09. Status: **implemented, disabled, awaiting owner authorisation of sources**.
Nothing in this document has been independently reviewed.

## 1. What exists now

| Part | State |
|---|---|
| Economic calendar (event, currency, time, impact, previous / forecast / actual where the source provides them) | Built and already authorised (`calendar_enabled = true`, `forex_factory_authorized = true` in `johanna.toml`). **Active only when Johanna is started with `--config johanna.toml`**; the default start uses built-in settings (calendar off). |
| Headline reader (`integrations/adapters/news_feeds.py`) | Built, standard library only (no new dependency). RSS 2.0 and Atom. Off by default. |
| News page | Event risk, calendar tables, and headlines with search, currency, topic and "my instruments only" filters; publisher, time (shown in your time zone) and a link to the original for every item; per-source status. |
| Administrator visibility | Service health shows the news service (disabled / running / degraded / error); the News page lists each source's last success and last error. |
| Assistant and Trading Intelligence context | Headlines are passed as cited context items (title, publisher, time, currencies, link). Historical candidates never receive present-day headlines. News never changes eligibility, ranking, sizing or the Risk Engine's decision. |
| Fallback | When off or failing, the page says why ("switched off", "no source authorised", "every source failed", with the last successful time). Headlines are never invented or summarised into facts. |

## 2. Candidate sources (none authorised)

All four are official, free, public central-bank feeds. They need no account, API key or
subscription. Each URL must be checked by the owner before it is authorised: I have not fetched
any of them (no network calls were made for this work).

| Id | Publisher | URL | Currency |
|---|---|---|---|
| `fed-press` | Federal Reserve | https://www.federalreserve.gov/feeds/press_all.xml | USD |
| `ecb-press` | European Central Bank | https://www.ecb.europa.eu/rss/press.html | EUR |
| `boe-news` | Bank of England | https://www.bankofengland.co.uk/rss/news | GBP |
| `boj-whatsnew` | Bank of Japan | https://www.boj.or.jp/en/rss/whatsnew.xml | JPY |

Limits: central-bank feeds cover policy decisions, statements, speeches and publications. They
are not a general market-news wire and will not report, for example, geopolitical events or
broker-side news. A commercial news wire would need a paid provider, credentials and a separate
approval (not proposed here).

## 3. Behaviour and safeguards

- A feed is fetched only when `integrations.news_enabled = true` **and** its id is listed in
  `integrations.news_sources`. Unknown ids stop start-up with a configuration error.
- Fetching is lazy (on a News page or context request), cached for 15 minutes, with a 10-second
  timeout and a 2 MB size limit. There is no background worker, so no scheduler is involved.
- Documents that declare a DTD or entities are refused (XML entity-expansion protection).
  Items without a title or a timezone-qualified time are dropped, never given a guessed time.
  Only http(s) links are kept.
- One failing source never hides the others; a source that fails keeps its last successful
  items and reports the failure.

## 4. Approval needed

1. **Choose sources.** Which of `fed-press`, `ecb-press`, `boe-news`, `boj-whatsnew` to authorise
   (check each URL in a browser first, and check the publisher's terms of use for automated reading).
2. **Configuration change.** In `johanna.toml`, set `news_enabled = true` and
   `news_sources = ["…"]` under `[integrations]`. This changes a deployment setting, so it is yours
   to make. I have not edited `johanna.toml`.
3. **Restart** Johanna with `--config johanna.toml` (also activates the already-authorised calendar).
   You perform the restart.

Cost: none (public feeds, no key). Network: up to one request per authorised source every 15
minutes while the News page or the assistant context is in use.

## 5. Tests

`tests/test_news_feeds.py`. Every fetch is an injected fake; no test uses the network. The tests cover:

- RSS and Atom parsing;
- conversion to UTC;
- dropping undated, naive-time and untitled items;
- unsafe links;
- refusing DTDs and entities, oversized feeds and malformed XML;
- currency and topic association;
- contract conformance;
- lazy start;
- no fetch when disabled or unauthorised;
- refusal of unknown ids;
- per-source failure isolation;
- the all-failed state;
- cache lifetime and keeping the last good items after a failure;
- ordering, de-duplication, filtering and limits;
- configuration validation and the shipped default (off);
- workspace view states;
- headline context items for the AI;
- no decision authority in the module.
