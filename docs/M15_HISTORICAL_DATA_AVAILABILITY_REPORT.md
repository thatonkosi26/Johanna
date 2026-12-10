# Johanna — Historical M15 Data Availability Investigation

**Investigation date:** 2026-12-07  
**Status:** Read-only inventory and feasibility assessment. No M15 dataset was acquired, requested, or created.  
**Question:** Is there currently enough local Exness Standard Cent M15 history for EURUSDc, GBPUSDc, and USDJPYc to support the proposed independent TC2/BR1/RR3/LS1 holding-period study?

## 1. Executive verdict

**Recommendation: B — Existing data is insufficient, but a separately authorised MT5 historical export is technically feasible in principle.** This does not establish that Exness currently retains or will return the proposed 2016-to-data-freeze history for any symbol. The broker/terminal history depth remains unknown for all three instruments.

No suitable local M15 OHLC dataset was found for EURUSDc, GBPUSDc, or USDJPYc. The converted research inventory contains EURUSDc H1 only. The project data partitions contain EURUSD H1/M5 bars and EURUSD ticks, not the intended cent-symbol M15 history. M15 spread-capture snapshots also exist, but they are sampled bid/ask quotes from two collection sessions, not continuous historical M15 candles.

Source code proves that Johanna's MT5 adapter maps M15 and can request a caller-specified count of bars from an already connected terminal. The collector accepts M15 as a configured timeframe, but its current configuration is EURUSD M5/H1. Neither path has been exercised here, and neither proves that a terminal has the requested symbols or years of history. The existing history inspector accepts H1/H4/D1 only; the approved converter accepts H1 only. There is therefore no currently approved M15 export-to-replay conversion path.

The existing MT5 bar path returns bid OHLC by the MT5 Forex chart convention and a `spread_points` field when supplied. The field is not verified here as a complete, executable historical bid/ask series. No historical ask OHLC was found. As a result, the local evidence does not presently support faithful BUY-at-ask/SELL-at-ask simulation across the target period. Do not assume zero spread.

## 2. Exact locations and files inspected

### 2.1 Repository and local data inventory

- `C:\Users\thato\Downloads\Johanna\EURUSDc_H1_201601030000_202611202100.csv` — read header and first/last data rows only.
- `C:\Users\thato\Downloads\Johanna\data\clean\` — directory checked; absent.
- `C:\Users\thato\Downloads\Johanna\data\collectors\mt5\clean\manifest.json` — read.
- `C:\Users\thato\Downloads\Johanna\data\collectors\mt5\clean\symbol=EURUSD\timeframe=H1\year=2026\month=10\bars.parquet` — filename/partition inventory only; contents not opened in this investigation.
- `C:\Users\thato\Downloads\Johanna\data\collectors\mt5\clean\symbol=EURUSD\timeframe=M5\year=2026\month=10\bars.parquet` — filename/partition inventory only; contents not opened.
- `C:\Users\thato\Downloads\Johanna\data\collectors\mt5_ticks\clean\manifest.json` — read.
- `C:\Users\thato\Downloads\Johanna\data\collectors\mt5_ticks\clean\symbol=EURUSD\year=2026\month=10\ticks.parquet` — filename/partition inventory only; contents not opened.
- `C:\Users\thato\Downloads\Johanna\collectors.toml` — read.

### 2.2 Converted research inventory

I listed files under `C:\Users\thato\JohannaResearch\history\converted` and `...\history\reports`. The converted inventory contains only EURUSDc H1 c1, an intermediate c2 marked void, and the definitive c2 dataset. The definitive c2 directory contains:

- `C:\Users\thato\JohannaResearch\history\converted\EURUSDc\EURUSDc_H1_baseline_v1_c2_d51acdd392a6\EURUSDc_H1_manifest.json` — read.
- `C:\Users\thato\JohannaResearch\history\converted\EURUSDc\EURUSDc_H1_baseline_v1_c2_d51acdd392a6\EURUSDc_H1_quality.json` — read.
- `C:\Users\thato\JohannaResearch\history\converted\EURUSDc\EURUSDc_H1_baseline_v1_c2_d51acdd392a6.validation.json` — read.
- `C:\Users\thato\JohannaResearch\history\converted\EURUSDc\EURUSDc_H1_baseline_v1_c2_d51acdd392a6\EURUSDc_H1_baseline_v1.dataset.json` — file size/inventory only; body not opened for this report.
- `C:\Users\thato\JohannaResearch\history\converted\EURUSDc\EURUSDc_H1_CONVERSION_VALIDATION.md` — read.
- `C:\Users\thato\JohannaResearch\history\reports\EURUSDc_H1_baseline_v1_c2_conversion_quality_report.md` — read.

### 2.3 Existing sampled quote evidence

I inspected the local collector evidence JSON files as quote-capture artifacts, not as historical candle datasets:

- `C:\Users\thato\Downloads\Johanna\artifacts\mt5-cost-evidence\mt5-cost-evidence-20261205T111520Z.json`
- `C:\Users\thato\Downloads\Johanna\artifacts\mt5-cost-evidence\session-1\mt5-cost-evidence-20261207T004733Z.json`

The corresponding CSVs were inventoried but not opened:

- `C:\Users\thato\Downloads\Johanna\artifacts\mt5-cost-evidence\mt5-cost-evidence-20261205T111520Z.csv`
- `C:\Users\thato\Downloads\Johanna\artifacts\mt5-cost-evidence\session-1\mt5-cost-evidence-20261207T004733Z.csv`

These are two sampled quote-capture sessions. Their bid/ask observations can describe only the sampled moments and conditions; they cannot establish historical spread across 2016 onward or substitute for M15 OHLC bars.

### 2.4 Source and documentation

Inspected relevant sections of:

- `C:\Users\thato\Downloads\Johanna\src\johanna\adapters\mt5.py`
- `C:\Users\thato\Downloads\Johanna\src\johanna\collectors.py`
- `C:\Users\thato\Downloads\Johanna\src\johanna\history_exports.py`
- `C:\Users\thato\Downloads\Johanna\src\johanna\history_conversion.py`
- `C:\Users\thato\Downloads\Johanna\src\johanna\replay\dataset.py`
- `C:\Users\thato\Downloads\Johanna\scripts\inspect_history_export.py` and `scripts\convert_history_export.py` were inventoried; their behavior was checked through the source modules and CLI/documentation references, not executed.
- `C:\Users\thato\Downloads\Johanna\docs\JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md`
- `C:\Users\thato\Downloads\Johanna\docs\JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md`
- `C:\Users\thato\Downloads\Johanna\docs\JOHANNA_MT5_TIMESTAMP_INVESTIGATION.md`
- `C:\Users\thato\Downloads\Johanna\docs\JOHANNA_EMPIRICAL_VALIDATION_READINESS.md`
- `C:\Users\thato\Downloads\Johanna\docs\JOHANNA_M15_HOLDING_PERIOD_RESEARCH_SPECIFICATION.md`
- `C:\Users\thato\Downloads\Johanna\docs\D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md`

No database, journal, account service, or backup contents were inspected.

## 3. Existing historical-data inventory

### 3.1 Exness-labelled research history

The project root contains `EURUSDc_H1_201601030000_202611202100.csv`. Its header is the MT5 terminal Bars format with `<DATE>`, `<TIME>`, OHLC, tick volume, real volume, and `<SPREAD>`. The first row is `2016.01.03 00:00:00`; the last row is `2026.11.20 21:00:00`. These are **H1** source rows, not M15. The historical-data reports identify the source as an Exness MT5 export and record server `Exness-MT5Real21`; the MT5 Forex chart convention is bid bars, but the price basis is not independently provable from the CSV itself.

The definitive converted EURUSDc H1 c2 manifest reports 49,422 selected H1 candles, with a dataset fingerprint and conversion provenance. Its validated evaluation windows have warm-up beginning 2018-11-21 and run through the 2026-11-01 out-of-sample boundary marker; the last out-of-sample data candle is 2026-10-30T20:00:00Z. This is a period-windowed **H1** dataset, not a full copy of the raw H1 source and not M15 evidence. Its validation reports 21 checks passed, with explicit exclusions/flags and one unexplained missing H1 candle on 2025-09-03. The c1 dataset and intermediate c2 are not substitutes for the definitive c2 and none is M15.

### 3.2 Application collector data

The configured MT5 collector currently uses `symbols = ["EURUSD"]` and `timeframes = ["M5", "H1"]`. The local bar manifest reports 793 rows from 2026-10-23T13:00Z through 2026-10-30T22:55Z across its configured collection. Existing coverage documentation reports 83 H1 rows for the EURUSD H1 partition, with an expected weekend gap and one unexplained 47-hour gap. A timestamp investigation found the **inspected H1 partition's** stored labels are the MetaQuotes-Demo server clock, New York +7 hours, not UTC; that H1 partition is unsuitable for replay as-is. The associated M5 data was not opened in this investigation and was not used as a substitute.

The local tick manifest describes EURUSD ticks from 2026-10-23T23:59:57.129Z through 2026-10-30T23:00:00.989Z. It is not the target symbols' historical M15 OHLC, and its tick partition contents were not opened.

### 3.3 Per-instrument M15 matrix

| Instrument | Local M15 history found | First timestamp | Last timestamp | Coverage depth | Price convention | Historical spread available | Data quality | 2016 target | Research readiness |
|---|---|---|---|---|---|---|---|---|---|
| EURUSDc | **No** suitable M15 candle file found | Unknown | Unknown | Unknown | Unknown for M15; MT5 Forex bars are conventionally bid, not independently verified here | **No verified M15 history.** H1 source has a `<SPREAD>` column; its historical execution meaning is unverified. Sampled quote captures are not historical series. | Not assessed for M15 | **Unverified** | **Blocked** |
| GBPUSDc | **No** suitable M15 candle file found | Unknown | Unknown | Unknown | Unknown for M15; MT5 Forex bars are conventionally bid, not independently verified here | **No verified M15 history.** Sampled quote captures are not historical series. | Not assessed for M15 | **Unverified** | **Blocked** |
| USDJPYc | **No** suitable M15 candle file found | Unknown | Unknown | Unknown | Unknown for M15; MT5 Forex bars are conventionally bid, not independently verified here | **No verified M15 history.** Sampled quote captures are not historical series. | Not assessed for M15 | **Unverified** | **Blocked** |

“No” means no suitable file in the inspected local history/conversion and market-data inventories. It does **not** mean the Exness terminal lacks history. First/last timestamps, depth, per-row quality, and 2016 availability remain unknown for every requested M15 symbol.

## 4. Price convention and spread suitability

The replay dataset contract treats Forex OHLC as bid bars. The export inspector explicitly says that this convention cannot be verified from the file and asks for terminal symbol-property confirmation. The existing H1 CSV has a spread column; the adapter preserves MT5's rate `spread` value as `spread_points` when present. Existing documentation says the field's semantics are not established as verified cost evidence and replay does not currently use the historical field. No historical ask OHLC was found in the inspected formats or data inventory.

For the proposed executable-side replay:

- BUY entry at ask and BUY stop/target trigger/exit on bid require a validated historical spread or historical bid/ask series.
- SELL entry at bid and SELL stop/target trigger/exit on ask require the same spread/ask-side evidence.
- Bid OHLC plus a time-aligned spread value could support a documented ask reconstruction only if units, timing and missing-value behavior are established. A terminal spread field is not presumed to be the full intrabar ask path.
- OHLC still cannot determine the event order if stop and target are both touched in one candle. Stop-first is a conservative simulation convention, not an observed intrabar sequence.
- Weekend/market reopening gaps require the first available reopening price and explicit adverse-gap treatment; unexplained missing candles during an open simulated position prevent reliable classification of whether an exit occurred.

Until M15-side price and spread data is supplied and validated, the M15 history cannot meet the proposed specification's executable-side requirements. Do not assume zero spread. The December quote-capture files are snapshots from two market-hour sessions only and cannot be generalized to years of historical spreads.

## 5. MT5/Exness export feasibility

### 5.1 Verified in inspected code

- `src/johanna/adapters/mt5.py` maps `M15` to the MT5 package's `TIMEFRAME_M15` identifier. Its `read_bars(symbol, timeframe, count)` calls `copy_rates_from_pos` and converts returned bar-open epochs through the configured `ServerClock`. It returns OHLC, optional volume, and MT5 `spread` as `spread_points` when supplied.
- The adapter accepts a symbol string, so its code path is not hard-coded to EURUSD. This does not verify that the connected terminal lists EURUSDc, GBPUSDc, or USDJPYc or retains requested dates.
- `src/johanna/collectors.py` allows M15 in `SUPPORTED_TIMEFRAMES` and supports configured symbols/timeframes. The current `collectors.toml` is EURUSD M5/H1. That collector is a polling/rolling collection path, not a documented full-history backfill/export workflow.
- The existing terminal Bars export procedure is documented in `JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md`, including max-bars settings and CSV format. That guide scopes its examples and inspector workflow to H1/H4/D1; no M15 export was inspected or tested.
- `src/johanna/history_exports.py` only accepts `STEPS = {H1, H4, D1}`. `src/johanna/history_conversion.py` explicitly refuses any conversion whose approved rules are not H1. `src/johanna/replay/dataset.py` likewise accepts only H1/H4/D1. These components cannot currently produce an approved M15 replay dataset.

### 5.2 Not verified / requires a future authorised check

- Availability and earliest date of server history for each exact cent symbol.
- Whether Exness terminal export can return continuous M15 data back to 2016 for all three symbols.
- Whether the user's installed terminal's maximum-bars/history settings, cache, or server download behavior limit the export.
- Whether historical `spread_points` is available for every M15 bar and whether it corresponds to the necessary executable bid/ask modeling.
- Whether a terminal export can be produced for the exact intended Standard Cent account/server without identity or timestamp ambiguity.

The adapter's M15 code path is not evidence of broker-side historical depth. No API retrieval, terminal launch, or connection was performed for this investigation.

## 6. Zero-cost acquisition feasibility

A workflow using an already installed MT5 terminal and existing Python package could avoid a paid third-party market-data provider. The documented manual terminal export is a plausible no-additional-data-vendor path, subject to user authorization and actual server history availability. This is only a technical possibility, not confirmation that export is free of all costs or that the broker will provide the required history. No external vendor price, broker charge, or account entitlement was checked.

The existing Johanna export workflow is not ready for M15: the inspector has no M15 step and the converter is H1-only. A separately authorised M15 export would first need an approved read-only inspection/conversion design and tests, plus provenance/timebase checks. Alternatively, a future M15 adapter export could be designed, but it must preserve source timestamps, exact symbol, history bounds, hashes, and data-quality records and remain outside production `data/`.

## 7. Gaps against the M15 Holding-Period Research Specification

1. No local M15 OHLC file exists for any of the three symbols in the inspected inventories.
2. M15 source depth, UTC convention, first/last times, market-closure schedule, gaps, duplicates and invalid rows are unknown.
3. M15 export inspection, approved conversion, and replay dataset validation are unsupported by the current tools.
4. M15 replay and independent four-strategy replay are not implemented; replay timeframe configuration currently excludes M15.
5. No validated historical ask OHLC or complete executable-side spread series was found. Available `spread_points` fields are not established cost evidence.
6. The required 661 valid M15 warm-up candles cannot be confirmed for any instrument.
7. Existing H1/H4/D1 data cannot be substituted or resampled to create M15 history.
8. M15 quote snapshots cover only sampled moments in two sessions; they do not supply historical candles or historical spread coverage for the proposed period.

## 8. Recommended next step

Choose **B** for all three instruments, with instrument-by-instrument readiness decisions:

1. Obtain separate authorization for a user-controlled, read-only check of history availability in the existing Exness MT5 terminal. The later check should request only dates/counts and exact-symbol M15 bars needed to establish availability; it must not run until approved.
2. Before collecting or converting full exports, approve an M15-specific inspector/converter design. It must validate exact broker symbol, timeframe, original server clock and bar-open convention, UTC conversion evidence, source and output hashes, OHLC quality, duplicates, alignment, and gap/closure classification; it must never repair or fill rows silently.
3. For each instrument separately, record actual first/last M15 times, counts, missing intervals, spread-field presence/units, and whether at least 661 valid warm-up bars and the approved evaluation windows are available. If one symbol fails, keep that cell blocked without preventing a separately approved study of another ready symbol.
4. Resolve price-side/spread methodology and M15 periods through the holding-period protocol approval before replay registration. Do not infer any approval from this availability report or from H1 evidence.

If an authorized history-depth check shows that 2016 coverage is absent or materially incomplete, revise the period only through an explicit research decision; do not use another timeframe or feed to fill the gap.

## 9. Explicit activity statement

This investigation did not launch MT5, connect to a terminal or Exness account, call `mt5.initialize()` or any MT5 API, request bars or ticks, or collect/export data. It did not run history conversion, validation against M15, replay, registration, tests, or Git. No source code, configuration, dataset, production cost terms, journal, database, or registry was modified. The only created file is this documentation report.

