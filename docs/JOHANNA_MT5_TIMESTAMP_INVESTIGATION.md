# Johanna — MT5 Timestamp Investigation (2026-11-20)

**Scope:** source code and documentation only. No production data was opened for this investigation, rewritten or migrated. The one data observation used (the EURUSD H1 file's write time and contents) comes from the earlier, approved read-only inspection: `JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md`.

| Item | State |
|---|---|
| Investigation | **Done** (source and documentation) |
| Correction and migration | **Proposed**, not implemented, **not authorised** in this task |
| Production data | **Not accessed and not changed** |

## 1. Summary

**What is wrong:** the 793 collector bars from 23–30 Oct 2026 (README), under `data/collectors/mt5/clean/`, carry `source_timezone = "UTC"`. Their timestamps are actually the **MetaQuotes-Demo server wall clock, New York + 7 h**. That is **UTC+3** for their whole range, which lies in US daylight saving time (until 1 Nov 2026).

Of these, the 83 H1 bars were inspected read-only. The remainder (M5, by the README's total) were not opened.

**How it happened:**
- The bars were written before server-clock conversion existed.
- The conversion (`ServerClock`) and the future-timestamp guard were added later, in an investigation that was interrupted before its migration tool and documentation were written.

**Root defect, still present:** the label `"UTC"` is **overloaded**. It means either "converted from a true-UTC server", which is correct for Exness, or "legacy, never converted". The code cannot tell these apart, and treats every `"UTC"` MT5 row as legacy.

## 2. How MT5 timestamps are interpreted now

| Step | Code | Behaviour |
|---|---|---|
| Raw value | MT5 `time` / `time_msc` | The trade server's **wall clock** encoded as epoch seconds, not UTC (`adapters/mt5.py` `ServerClock` docstring) |
| Conversion | `ServerClock.to_utc` (`adapters/mt5.py:242`) | Wall time minus `shift_hours`, localised in the IANA `zone` (DST from the zone database), then UTC. A repeated or skipped wall time raises `MT5AdapterError`. Identity when the zone is `UTC` and the shift is 0 |
| Bars | `MetaTrader5Adapter.bars` (`adapters/mt5.py:547`) | `timestamp = server_clock.to_utc(bar_time)`. Writes `source_timezone = server_clock.zone` (its comment: `"UTC"` also marks legacy rows) |
| Guard | `_reject_future` (`adapters/mt5.py:296`) | Refuses a tick or bar more than 60 s ahead of the computer's UTC clock (`MT5TimeBaseError`). It catches a positive server offset only on the **newest** bar of a read |
| Close times | `ServerClock.bar_close_utc`; `live_market.py:477` | Bar closes computed on the server clock (relevant for DST zones) |
| Exposure window | `live_market.py:564` | Day window converted with `clock.from_utc` |

**Where the clock is configured.** There are two independent settings, both defaulting to `UTC`/0:

| Setting | Read by | Current value |
|---|---|---|
| `[integrations] mt5_server_time_zone` / `mt5_server_time_shift_hours`, or the env var `JOHANNA_MT5_SERVER_TIME_ZONE` (`config.py:41`, `:150`) | Backend | No `johanna.toml` exists, so the defaults `UTC`/0 apply |
| `[mt5] server_time_zone` / `server_time_shift_hours` (`collectors.py:78`, `:167`) | Collector | Not set in `collectors.toml`, so `UTC`/0 |

Nothing checks that the two settings agree.

## 3. Where timestamps are labelled UTC

1. **Adapter** (`adapters/mt5.py:563`): `source_timezone = server_clock.zone`, which is `"UTC"` under the default.
2. **Collector dry-run mock** (`collectors.py:751`): synthetic rows labelled `"UTC"` (source `synthetic_mt5_mock`, not `MT5`).
3. **Parquet store** (`market_data.BAR_SCHEMA`): `timestamp` is typed `timestamp[us, tz=UTC]` with the metadata "UTC bar-open time". The store cannot record that a value is *not* UTC.
4. **Legacy rows** (written before `ServerClock`): server wall clock stored as UTC with `source_timezone = "UTC"`.

## 4. The cached fallback and the dashboard

| Step | Code | Behaviour |
|---|---|---|
| Store read | `MarketDataService.read_bars` (`data_services.py`) | Merges `data/clean/` (absent) and `data/collectors/mt5/clean/`; the later root wins |
| Fallback | `LiveMarketService.bars` → `_archived_bars` (`live_market.py:1413`, `:1434`) | Used when MT5 is unavailable and no in-memory entry exists. `time_basis = "legacy_server_time"` if **any** row is `source == "MT5"` with `source_timezone == "UTC"`, else `"utc"`. Closure `UNKNOWN`; status `CACHED`; source `parquet_archive` |
| Chart | `web/modules/chart.js:102-107` | CACHED notice. With `legacy_server_time` it adds: "recorded in MT5 server time, not UTC, so their times are shifted" |
| Analysis | `analysis/snapshot.py:202` | A snapshot whose `time_basis` is not `utc` is refused (`legacy_time_basis`). T2 also refuses CACHED, so T6 returns R1. **No decision is ever made on these bars** |
| Status | `MarketDataService.status` (`data_services.py`) | Reports `latest_bar` from stored timestamps. Legacy bars show **3 h later** than reality. Freshness itself uses the collector's success time, not bar times |
| Collector guard | `_refuse_legacy_mt5_data` (`collectors.py:894`) | When a **non-UTC** server clock is configured, refuses to collect into a store holding `"UTC"`-labelled MT5 rows |

## 5. Code paths that depend on the convention

| Path | Dependence | Status today |
|---|---|---|
| Live bars, ticks and exposure | `ServerClock` configuration | Correct for a true-UTC server (Exness) under the defaults |
| Legacy detection (fallback `time_basis`, collector guard) | `source_timezone == "UTC"` means legacy | **Ambiguous:** a correct Exness collection would *also* be labelled `"UTC"` and would be reported as legacy server time, a false warning |
| Collector guard | Runs only when the configured clock is non-UTC | Never runs under the current UTC defaults |
| T2/T6 analysis | Refuses non-`utc` time bases and CACHED data | Safe |
| Historical replay (`johanna.replay`) | Takes explicit UTC candles; never reads the Parquet store | **Not affected**. The coverage report already classed this file as unusable |
| README line 189 | "MT5 rate timestamps are treated as UTC bar-open times" | **Stale**; contradicts `ServerClock` |

## 6. Why the warning names files that do not exist

`collectors._refuse_legacy_mt5_data` tells the user to run `python -m johanna.mt5_timestamp_migration` and to read `docs/mt5-timestamps.md`. Neither exists in this checkout.

`docs/product-direction-review.md` ("Status of in-progress work", lines 30–60) records why:
- the MT5 timestamp investigation was interrupted partway;
- `ServerClock`, the future guard and the collector guard were written;
- "the migration utility, `docs/mt5-timestamps.md` (referenced in an error message), and tests for the new conversion" were **not written**.

The same section records the root-cause evidence from earlier read-only probes:
- raw epochs were exactly +7,200 s ahead in US winter and +10,800 s ahead in US summer;
- they switched on the **US** DST dates, so the server is New York + 7;
- the stored 793 bars are at raw epochs, **+3 h**.

The earlier coverage report's EET/EEST attribution is corrected accordingly: `JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md` §3.

## 7. Impact

- **Historical replay:** none in practice. The replay never reads the store; the file is excluded (83 candles, wrong time base). The new export inspector refuses undeclared or contradicted clocks, so the same mistake cannot enter replay data.
- **Dashboard fallback:**
  - legacy bars are shown 3 h late, but labelled as shifted;
  - analysis refuses them;
  - after a correct Exness collection, the `"UTC"` heuristic would falsely warn on correct bars, and would mix them with legacy rows in one CACHED series.
- **Status page:** `latest_bar` reads 3 h late for legacy rows.
- **Trading:** none. CACHED data is never actionable, and Phase 4 uses live data only.

## 8. Proposed correction and migration (not implemented; needs separate approval)

1. **Unambiguous label (code):**
   - new rows record the clock explicitly, e.g. `source_timezone = "UTC"` plus a new provenance value `time_conversion = "server_clock:UTC+0h"`;
   - or keep the schema and write the zone and shift as `"UTC@0"`, so a bare legacy `"UTC"` stays distinguishable;
   - legacy detection then keys on the *absence* of the explicit marker;
   - tests for both kinds of row.
2. **One clock setting:** derive the collector clock from the backend setting, or refuse to start when they disagree.
3. **Migration tool `johanna.mt5_timestamp_migration`** (offline; backend and collector stopped):
   - inputs: the store root, the server clock of the legacy data (`America/New_York`, shift 7) and an explicit list of partitions;
   - dry run by default: report every row's old and new timestamp, the partition moves (a −3 h shift can move bars across day or month boundaries) and any wall time that cannot be converted;
   - write mode: a new store root (never in place); rows converted with `ServerClock.to_utc`, original values kept in provenance (`source_timezone = "America/New_York"`, shift 7, original epoch); manifest records the tool version, input SHA-256s and counts.
4. **Documentation:** write `docs/mt5-timestamps.md`; correct README line 189.

**Backup, validation and rollback:**

| Step | Requirement |
|---|---|
| Backup | Copy `data/collectors/mt5/` (and the collector state) to a dated directory outside `data/`. Verify a per-file SHA-256 manifest. Never delete the original during migration |
| Validation | Row counts equal; every new timestamp = old − 3 h (for this range); no duplicates; OHLC unchanged; the H1 weekly anchor (`johanna.history_exports`) is `ESTABLISHED` on the migrated H1 data; `read_bars` returns `time_basis = "utc"`; dashboard fallback checked manually |
| Switch | Point `collector.output_dir` at the migrated root, or swap directories, only after validation and only with your approval and restart |
| Rollback | Restore the backup directory (or re-point `output_dir`). Verify against the SHA-256 manifest. The journal is untouched by this migration |

**Simplest alternative:** the bars are 8 days of demo-server data with no research value. Archive the directory outside `data/` and let the collector start a fresh, correctly labelled store. This still needs the label fix (step 1) to avoid false legacy warnings, and your approval.
