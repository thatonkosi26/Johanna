# Johanna — Historical Data Coverage Report (2026-11-20)

**Authorisation:** user approval of 20 November 2026 to read, read-only, the specific Parquet files needed for EURUSD, GBPUSD and USDJPY × H1, H4 and D1.

**Verdict:** **none of the nine combinations has enough history for a baseline replay.**
- Eight combinations have **no Parquet file at all**.
- The only in-scope file, EURUSD H1, holds **83 candles over 8 days**, while one evaluation needs a 661-candle window.
- Its timestamps are **labelled UTC but are demonstrably not UTC**: they are the MetaQuotes-Demo server clock, New York + 7 h, i.e. +3 h for this range (§3, corrected).

No replay was run, and no data was repaired, discarded, moved or written.

## 1. How the files were located (minimum access)

1. **From source code, without opening `data/`:** the bar store layout is `<root>/clean/symbol=<S>/timeframe=<TF>/year=<YYYY>/month=<MM>/bars.parquet` (`market_data.ParquetBarStore`). The application reads two roots (`application.py`, `bar_roots`):
   - `data/clean/`: imported history (`python -m johanna.ingestion`);
   - `data/collectors/mt5/clean/`: the live MT5 collector (`collectors.toml`: `output_dir = "data/collectors"`, symbols `["EURUSD"]`, timeframes `["M5", "H1"]`).
2. **Existence tests** for the nine exact partition directories in both roots.
3. **Symbol-label check:** symbol labels are user-supplied at import, so an alternative spelling was possible. Only the `symbol=*/timeframe=*` directory **names** were listed, no contents:
   - `data/clean/` **does not exist**;
   - the collector root holds only `symbol=EURUSD/timeframe=H1` and `symbol=EURUSD/timeframe=M5`. M5 is out of scope and was not opened.
4. **Project outside `data/`:** the only Parquet files are synthetic pytest artefacts under `.pytest_cache/acceptance-tmp/`. They are not historical data and were not opened.

**File read (the only one):**

| Path | Bytes | SHA-256 (file) |
|---|---|---|
| `data/collectors/mt5/clean/symbol=EURUSD/timeframe=H1/year=2026/month=10/bars.parquet` | 7,622 | `316535d64b1a8643ca924229e79ca4b94c01623d50fd1332e4d7ba30964995c8` |

It was opened in read mode by a script in the session scratchpad, outside the project. Nothing was written anywhere under `data/`.

**Not accessed:**
- `manifest.json` files;
- the M5 partition;
- the tick store;
- collector state;
- the journal, keys, backups and WAL/SHM files;
- MT5, the broker and production services.

## 2. Coverage by combination

| Symbol | TF | Exact file | Earliest | Latest | Candles | Duplicates | Invalid | Gaps | Enough history? |
|---|---|---|---|---|---|---|---|---|---|
| EURUSD | H1 | `data/collectors/mt5/clean/symbol=EURUSD/timeframe=H1/year=2026/month=10/bars.parquet` | 2026-10-23T13:00 (labelled UTC) | 2026-10-30T22:00 (labelled UTC) | 83 | 0 | 0 | 2 (1 weekend, 1 unexplained) | **No**: 83 < 661 window; **0** evaluations possible |
| EURUSD | H4 | none | — | — | 0 | — | — | — | **Unavailable** |
| EURUSD | D1 | none | — | — | 0 | — | — | — | **Unavailable** |
| GBPUSD | H1 | none | — | — | 0 | — | — | — | **Unavailable** |
| GBPUSD | H4 | none | — | — | 0 | — | — | — | **Unavailable** |
| GBPUSD | D1 | none | — | — | 0 | — | — | — | **Unavailable** |
| USDJPY | H1 | none | — | — | 0 | — | — | — | **Unavailable** |
| USDJPY | H4 | none | — | — | 0 | — | — | — | **Unavailable** |
| USDJPY | D1 | none | — | — | 0 | — | — | — | **Unavailable** |

Data is not resampled from another timeframe, such as H1 to H4 or M5 to H1. That would be creating data the archive does not contain.

## 3. EURUSD H1: data-quality detail

**Schema and labels:**
- Canonical `BAR_SCHEMA` 1.0.0, with metadata "UTC bar-open time".
- All 83 rows: `symbol EURUSD`, `timeframe H1`, `source MT5`, `source_timezone UTC`, `source_timestamp_convention bar_open`.
- Timestamp type `timestamp[us, tz=UTC]`.

**Row-level checks:**

| Check | Result |
|---|---|
| Sorted ascending | Yes |
| Duplicate timestamps; duplicate (timestamp, source) | 0; 0 |
| Misaligned to the hour | 0 |
| Inconsistent OHLC or non-positive prices | 0 |
| Null tick volume / real volume | 0 / 0 |
| Replay validator (`replay.dataset.validate_candles`, H1) | **Valid** (83 candles; dataset fingerprint `sha256:75b6a1bb5782effa25b81342cd959836de60e7bf2954f075cf0927d41473ef4d`) |

**Gaps** (open times as labelled):

| After | Next | Missing hours | Classification |
|---|---|---|---|
| Fri 2026-10-23 23:00 | Mon 2026-10-26 00:00 | 48 | Weekend closure (expected) |
| Wed 2026-10-28 10:00 | Fri 2026-10-30 10:00 | 47 | **Unexplained**: EURUSD trades Wednesday to Friday. Consistent with the collector not running, but the cause cannot be determined from the file |

**Daily coverage:**

| Day | Bars | Hours |
|---|---|---|
| Fri 23 Oct | 11 | 13–23 |
| Mon 26 Oct | 24 | 00–23 |
| Tue 27 Oct | 24 | 00–23 |
| Wed 28 Oct | 11 | 00–10 |
| Fri 30 Oct | 13 | 10–22 |

**Timestamp time zone: labelled UTC, demonstrably not UTC.**

1. **File write time:** the file was last written at **2026-10-30 21:00:39 UTC** (local SAST 23:00:39). It contains a bar labelled as opening at **22:00 UTC** that day. A true UTC label is impossible, because that bar would not have opened until an hour after the file was written.
2. **Week start:** the week begins at Monday 00:00 with no Sunday-evening bars. That is the pattern of a "New York + 7" server, whose week opens at Monday 00:00 server time (Sunday 17:00 New York).
3. **Established offset: +3 h (server clock = New York + 7 h).** Earlier read-only probes, recorded in `docs/product-direction-review.md` (lines 46–57), found:
   - raw MT5 epochs +2 h ahead in US winter and +3 h in US summer, switching on the **US** DST dates;
   - the stored 793 collector bars of 23–30 Oct 2026 at raw epochs, i.e. **+3 h** throughout (US daylight saving lasted until 1 Nov 2026).

   The README states the same (MetaQuotes-Demo server, UTC+3 for this range).
4. **Known pattern in the code:** this is the legacy case `collectors._refuse_legacy_mt5_data` describes: bars stored as `source_timezone == "UTC"` while their timestamps are server wall clock. `docs/live-market-workspace-audit.md` L3 likewise notes that the archive fallback shows a different broker's (MetaQuotes-Demo) prices.

> **Correction (2026-11-20, later the same day):** the first version of this section attributed the offset to an EET/EEST clock. It inferred a Friday close moving from 23:00 to 22:00 across the EU clock change on 25 Oct. That was wrong:
> - the 30 Oct series ends at 22:00 because collection stopped; it is not a weekly close;
> - the established clock is New York + 7 (+3 h here), as above.
>
> The conclusion is unchanged: the labels are not UTC and the file is unusable for replay. Full analysis: `docs/JOHANNA_MT5_TIMESTAMP_INVESTIGATION.md`.

**Consequence:** this file is not on the time base the replay contract requires: Exness UTC bar-open times, `JOHANNA_HISTORICAL_REPLAY_FRAMEWORK.md` §3. It is probably also from a different broker feed than the live Exness account. The replay validator accepts it only because the labels *claim* UTC. The defect was not repaired: no hours were shifted and no rows were dropped.

## 4. Conclusion and what is needed

**The archive cannot support any of the nine combinations:**
- eight are absent;
- one has 83 candles, with an unexplained 47-hour gap and a wrong time-zone label.

**A baseline needs a new, user-supplied history.** Recommended requirements:
- Exness bid bars on the live server's UTC clock, H1, H4 and D1 for the three symbols;
- coverage from **2016-01-01** to the end of the last complete month (`JOHANNA_BASELINE_EVALUATION_PROTOCOL.md` §3);
- stored **outside** the production `data/` directory.

The options and the decision are in the protocol §8.
