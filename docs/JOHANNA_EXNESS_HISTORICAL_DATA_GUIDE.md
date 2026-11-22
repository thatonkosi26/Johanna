# Johanna — Exness Historical Data Guide (2026-11-20)

| Item | State |
|---|---|
| Read-only export inspector (`src/johanna/history_exports.py`, `scripts/inspect_history_export.py`) | **Implemented and tested** (synthetic exports) |
| Converter or loader to the replay format | **Proposed** (design in §7); not implemented |
| Exporting from MT5 | **Your action.** Claude has no MT5 access (not authorised) |
| Import into production `data/` | **Not authorised and not planned.** All files stay outside `data/` |
| Inspection of a real export | **Not executed:** no sample export has been supplied |

## 1. What is needed

| Symbol | Timeframes | Coverage wanted (protocol) |
|---|---|---|
| EURUSD | H1, H4, D1 | 2016-01-01 → past 2026-11-01 |
| GBPUSD | H1, H4, D1 | same |
| USDJPY | H1, H4, D1 | same |

**Why these dates:**
- Development decisions start at 2019-01-01; out-of-sample ends at 2026-11-01 (candle closes, end excluded).
- Each decision needs **660 earlier candles** of warm-up. This comes from the implementation (`required_candles(DEFAULT_DECISION_PARAMETERS)` = 661, including the decision candle) and is checked by a test. For D1 that is about 2.1–2.6 years before 2019, hence 2016.
- **Export past 2026-11-01** (e.g. to the export date). 2026-11-01 is a Sunday, so only a later candle proves that the period's final Friday close is complete.

**Exness may not supply this depth for every symbol and timeframe.** The inspector reports what each file actually covers. A combination that falls short is reported **unavailable**; it is never extended or filled.

## 2. Exporting from MT5 (your steps)

1. Log in to the Exness MT5 terminal: a read-only session is enough, and no trading is involved.
2. Allow enough history: *Tools → Options → Charts → Max bars in chart*, set to "Unlimited" or a very large value.
3. *View → Symbols* (Ctrl+U) → **Bars** tab. Choose the symbol as your account names it (e.g. `EURUSDm`), the timeframe and the date range, then **Request**. The terminal downloads history from the server.
4. **Export Bars** to a CSV. Keep the default file name: it contains the symbol and timeframe, which the inspector cross-checks.
5. Repeat for the nine combinations. Record:
   - the **server name** shown in MT5;
   - the account type;
   - the date and time of each export.
6. Store the files **outside** the project's `data/` directory, e.g. `C:\Users\<you>\JohannaResearch\history\exports\`. Mark them read-only if you like.
7. Optionally, check *Symbol → Specification* for the chart price basis. Forex bars are **bid** by MT5 convention.

## 3. Supported export formats

| Format | Recognised by | Time column |
|---|---|---|
| MT5 terminal "Bars" export | Header `<DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>`; tab, comma or semicolon. D1 may omit `<TIME>` | `YYYY.MM.DD HH:MM[:SS]`: server wall clock |
| Same, without header | 9 columns in that order | Same |
| MetaTrader5 Python package CSV | Header `time,open,high,low,close[,tick_volume,spread,real_volume]` | Epoch seconds **of the server wall clock** (not UTC, despite the name), or `YYYY-MM-DD HH:MM[:SS]` |

**Encoding:** UTF-8 (with or without BOM) or UTF-16 with BOM.

## 4. Running the inspector

```
python scripts/inspect_history_export.py --file C:\...\exports\EURUSDm_H1_....csv ^
    --symbol EURUSD --timeframe H1 --source-timezone UTC --server-label "<server name>" ^
    --out C:\...\reports\EURUSD_H1.inspection.json

python scripts/inspect_history_export.py --file C:\...\exports\EURUSDm_D1_....csv ^
    --symbol EURUSD --timeframe D1 --source-timezone UTC --server-label "<server name>" ^
    --h1-evidence C:\...\reports\EURUSD_H1.inspection.json --out C:\...\reports\EURUSD_D1.inspection.json
```

**It reports:**
- **File:** format, delimiter, columns, SHA-256.
- **Identity:** declared versus file-name symbol and timeframe.
- **Coverage:** candle count; first and last **original** timestamp.
- **Data checks, never repaired:**
  - duplicates and out-of-order rows (chronology);
  - invalid OHLC;
  - candles misaligned on the server clock;
  - unparseable rows, with line numbers.
- **Price basis:** bid by MT5 convention, which the file cannot prove; spread column present or not.
- **Timestamps:** status, method, evidence, conversion allowed, confirmation required.
- **Once timestamps are established:**
  - the UTC first and last open;
  - UTC alignment (replay compatibility);
  - gaps classified as `weekend`, `year_end_holiday` or `unexplained`;
  - protocol sufficiency: warm-up count before 2019, development coverage, data beyond 2026-11-01, and unexplained gaps per period.

**Verdicts and exit codes:**

| Verdict | Exit |
|---|---|
| `READY_FOR_CONVERSION` | 0 |
| `CONFIRMATION_REQUIRED` | 3 |
| `REJECTED` | 4 |
| `TIMESTAMPS_INCONSISTENT` | 4 |
| `REPLAY_INCOMPATIBLE` | 4 |
| `INSUFFICIENT_HISTORY` | 5 |
| Refused path | 2 |

The tool reads the export and writes only the report. It refuses any path inside `data/`, and refuses a report path equal to the export.

## 5. Timestamp safety: the rules the tool enforces

1. **Originals are preserved.** Original timestamp text is reported unchanged. A UTC view exists only in memory and only when the semantics are established.
2. **Never UTC by default.** MT5 bar times are the trade server's wall clock in every format. Without `--source-timezone` the status is `UNKNOWN` and conversion is refused.
3. **No fixed offsets.** The clock is declared as an IANA zone plus a whole-hour shift (the live adapter's `ServerClock`). Daylight saving comes from the zone database.
4. **Evidence, not trust.** Exness documents GMT+0 server time, and the README and config defaults assume it. The tool still verifies the declaration against the data:
   - **H1:** in every complete week the last bar must open at **16:00 New York** (the FX close at 17:00 New York). This must hold in both US DST regimes and in at least one week where US and EU daylight saving disagree; those weeks expose a wrong DST rule.
   - Any contradiction: `INCONSISTENT`.
   - Fewer than 4 checked weeks per regime, or no transition week: `UNKNOWN`.
   - Weeks without a Friday close, and Fridays with a recorded holiday early close (24 or 31 December), are not used as clock evidence.
   - **Inspector v3 (2026-11-21):** year-end weeks are no longer skipped wholesale, because that hid six EURUSDc session-anomaly weeks. Every complete week is grouped by its New York trading week and classified from its actual boundary bars as `on_time`, `early`, `late`, `holiday` or `incomplete`. `holiday` applies only to the specific closures (25 December and 1 January closed; 24 and 31 December early closes), and the observed bars are recorded as evidence. An early close whose preceding hours are not contiguous is `incomplete`, never `early`. An early opening needs an observed bar, so missing data cannot create one.
5. **H4 and D1** cannot show the close to the hour. They are `UNKNOWN` unless you pass the **established H1 report of the same server label and declared clock** (`ESTABLISHED_VIA_H1`).
6. **DST edge cases.** Wall times that the declared zone repeats or skips cannot be converted. They are counted, and the status becomes `UNKNOWN`.
7. **Replay compatibility.** After conversion, H4 bars must start on 00/04/…/20 UTC and D1 bars at 00:00 UTC. A New-York-close server's D1 days start at 21:00/22:00 UTC: `REPLAY_INCOMPATIBLE`, never shifted.
8. **When the semantics cannot be established, the tool stops and asks.** Status `UNKNOWN` means confirmation is required. Status `INCONSISTENT` means the declaration is contradicted and must be corrected.

**Tested cases** (synthetic exports on known clocks):
- a true-UTC server declared UTC: established;
- a New-York+7 server declared UTC: inconsistent;
- the same server declared `America/New_York` with shift 7: established;
- an Athens (EU-DST) server declared New York+7: inconsistent **only in transition weeks**, and detected;
- epoch CSV treated as server wall clock;
- the repeated autumn hour rejected;
- D1 via H1 evidence: established; evidence from another server: refused.

## 6. Price basis and costs

- **Bars are bid** (MT5 Forex convention). The replay adds an assumed spread only when one is given.
- The export's `<SPREAD>` column (points) is detected. It is **not** used as cost evidence: costs remain **unknown** in the baseline, and results are gross-only, labelled cost-incomplete.

## 7. Proposed converter and loader (design only; needs approval)

**Input:** one export with its `READY_FOR_CONVERSION` inspection report. The converter refuses anything else and re-verifies the export's SHA-256 against the report.

**Output:** a replay dataset JSON outside `data/`:

```json
{
  "metadata": {
    "provenance": {"source": "Exness MT5 terminal export", "server": "<server label>",
                    "symbol_as_exported": "EURUSDm", "file_name": "...", "file_sha256": "sha256:...",
                    "exported_at": "<your record>", "converter_version": 1},
    "timestamps": {"convention_status": "established", "original_convention": "server wall clock, bar open",
                   "source_timezone": "UTC", "server_shift_hours": 0,
                   "conversion_method": "ServerClock.to_utc (IANA zone database)",
                   "evidence_report_sha256": "sha256:..."},
    "inspection_report_sha256": "sha256:..."
  },
  "candles": [{"t": "2019-01-02T00:00:00Z", "o": 1.14, "h": 1.15, "l": 1.13, "c": 1.14,
               "v": 1234, "spread_points": 5, "source_time": "2019.01.02 00:00:00"}]
}
```

**What it preserves:**
- the original file (never modified; referenced by its hash);
- each candle's original timestamp (`source_time`) next to its UTC `t`;
- the source file hash;
- provenance;
- the inspection report.

**Its use downstream:** `johanna.replay_registry.identity_for` reads `metadata.provenance` and `metadata.timestamps` into the experiment identity. Out-of-sample registration requires `convention_status: "established"`.

**Never:**
- writes into `data/`;
- overwrites the existing EURUSD H1 Parquet file;
- fills gaps;
- shifts time without an established declaration.

## 8. Recommended storage layout (outside `data/`)

```
C:\Users\<you>\JohannaResearch\history\
    exports\    original MT5 exports (read-only)
    reports\    inspection reports (JSON)
    datasets\   converted replay datasets (after the converter is approved)
    registry\   experiment registrations, run claims, result records
    results\    replay outputs
```

## 9. Validation of this task's changes

| Category | Tests | Python 3.13 (`.venv`) | Python 3.11 (`.venv311`) |
|---|---|---|---|
| Export inspection (`test_history_exports.py`) | 18 | 18 passed | 18 passed |
| Boundaries (`test_replay_boundaries.py`) | 13 | 13 passed | 13 passed |
| Registration (`test_replay_registration.py`) | 16 | 16 passed | 16 passed |
| Existing replay (`test_replay_framework.py`) | 43 | 43 passed | 43 passed |
| Diagnostics (`test_strategy_diagnostics.py`) | 39 | 39 passed | 39 passed |
| Market analysis, including the import guard (`test_market_analysis.py`) | 52 | 52 passed | 52 passed |
| Server clock (`test_server_clock.py`, reused `ServerClock`) | 18 | 18 passed | 18 passed |
| Ruff check / format | — | All checks passed; 188 files formatted | — |
| Full suite (regression; one run each, sequential, 14:59–15:22 UTC) | — | **1 failed**, 2,548 passed, 1 skipped (browser) | **2,549 passed**, 1 skipped |

**The Python 3.13 browser failure:** `tests/test_browser_smoke.py::test_theme_and_timezone_changes_keep_the_viewport_and_time_labels`. It timed out waiting for `.page-heading h1`, the same page-load-timeout class as the earlier Windows/Edge intermittents.
- **Classification under the proposed browser policy (D1):** unclassified, probable environmental. It is a page-load timeout, but no network capture was attached and no individual re-run was made; the brief says not to re-run for a clean result.
- **Relevance:** no web, API or backend code was changed by this task.
- **Skip:** the single skip in each run is the existing POSIX `chmod` test.
