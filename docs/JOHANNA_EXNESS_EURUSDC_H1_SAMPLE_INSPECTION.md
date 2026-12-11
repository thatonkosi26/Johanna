# Johanna — Exness EURUSDc H1 Sample Inspection (2026-11-21)

| Item | Result |
|---|---|
| Inspector verdict (official run, no clock declared) | **`CONFIRMATION_REQUIRED`, exit code 3** |
| Timestamp convention | **`UNKNOWN`**. The strongest hypothesis is a GMT+0 server wall clock. It fits every week from 21 Feb 2020 onwards, but **not** the whole file |
| Suitable for later conversion | **Not as it stands.** See §8 |
| Conversion, import, replay, registration | **None done** |

## 1. File inspected

| Item | Value |
|---|---|
| Path | `C:\Users\thato\Downloads\Johanna\EURUSDc_H1_201601030000_202611202100.csv` |
| SHA-256 | `83f60789b3fb2b9b1ae9293d0e6f5b8834e72f74a7e933251407c6eb91114489` |
| Size / last modified | 3,704,936 bytes / 2026-11-21 00:40:17 +02:00. Both the hash and the modification time were **identical before and after the inspection** |
| Format | MT5 terminal "Bars" export (`mt5_terminal_bars`) |
| Encoding | ASCII, which is valid UTF-8; no byte-order mark; CRLF line endings |
| Delimiter / columns | Tab / `<DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>` |
| Time format | `YYYY.MM.DD HH:MM:SS`. These are the original values, kept unchanged in the reports |

## 2. Symbol and timeframe

**The symbol is EURUSDc, and that identity is kept.** It is recorded as `EURUSDc` in this report, and the JSON reports keep it through the file name.

**What the contents can and cannot show:**
- **Symbol:** an MT5 Bars export has no symbol column, so the contents cannot prove it. The prices are consistent with the EUR/USD price family: 0.95355 to 1.25546, with 5 decimals.
- **Timeframe:** from 1 March 2017 08:00 onwards the bars are spaced hourly and all fall on whole hours, so they are **H1**. Before that the file holds daily bars, not H1 (§5).

**Tool limitation (not changed in this task):** the inspector accepts only `EURUSD`, `GBPUSD` and `USDJPY` as its instrument parameter, so it ran with `--symbol EURUSD` as the price family.
- This was done explicitly, not as a silent mapping. The file name, and therefore `EURUSDc`, is preserved in both reports.
- **EURUSDc is not equivalent to EURUSD for costs.** On Exness, the suffix marks a separate account-type instrument, whose spread and contract terms may differ.
- The converter design (guide §7, `symbol_as_exported`) already carries the exported name. The inspector itself should gain the same field before it is used again.

## 3. Coverage and candle count

| Item | Value |
|---|---|
| Candles | **60,909** |
| First original timestamp | `2016.01.03 00:00:00` |
| Last original timestamp | `2026.11.20 21:00:00` |
| First true H1 sequence | `2017.03.01 08:00:00` |
| Rows before that | **360 daily bars** (310 in 2016, 50 in 2017), all stamped 00:00, every one with tick volume 1 and spread 0 |

**The file name does not prove coverage.** The name says `201601030000`, but true H1 data start only on 1 March 2017. The 360 earlier rows are daily-granularity bars inside an H1 file.

| Year | Candles |
|---|---|
| 2016 | 310 (daily) |
| 2017 | 5,150 |
| 2018 | 6,190 |
| 2019 | 6,252 |
| 2020 | 6,283 |
| 2021 | 6,269 |
| 2022 | 6,240 |
| 2023 | 6,216 |
| 2024 | 6,240 |
| 2025 | 6,215 |
| 2026 | 5,544 (to 20 Nov) |

## 4. Data-quality findings

| Check | Result |
|---|---|
| Unparseable rows / structural problems | 0 |
| Duplicate timestamps | 0 |
| Out-of-order rows | 0 |
| Invalid OHLC (non-positive, or high/low not bracketing open/close) | 0 |
| Misaligned on the source clock (not on a whole hour) | 0 |
| Flat bars (O = H = L = C) | 0 |
| `<VOL>` (real volume) | 0 on every row, which is normal for Forex |
| `<SPREAD>` = 0 | 2,099 rows. 360 of them are the pre-2017 daily rows; the rest are mostly 2017 and Sept 2021 – Jan 2022. Spread is **not** used as cost evidence |
| Price basis | Bid by MT5 convention; the file cannot prove it. Confirm in the terminal's symbol properties |

**Anomalies the inspector does not detect (found by the separate diagnostics in §9):**
1. **Daily bars inside the H1 file** (2016-01-03 to 2017-03-01; 360 rows). They sit on whole hours, so they pass the alignment check. An inspector change should flag rows whose spacing contradicts the timeframe.
2. **Sunday 00:00 "stub" bars:** 222 in total, of which 163 come after true H1 data starts (2018-07-08 to 2021-08-15). **137 fall inside the development period.**
   - Each is a lone bar at Sunday 00:00 on the server clock, about 21 hours before the weekly open, while the market is closed.
   - Their tick volumes are around 150, so they are not empty placeholders.
   - Their origin is not known: they may be weekend or late-Friday ticks under one timestamp. They would enter the T6 window as ordinary candles.

## 5. Missing history and gaps

The inspector **did not classify gaps** in the official run. Weekend gaps can only be told apart from unexplained ones once the timestamps are established. It counted **1,043 gaps** larger than one hour.

**Diagnostic classification on the raw server clock, from 2017-03-01 08:00, ignoring stub bars.** This is a provisional reading under the GMT+0 hypothesis, not the tool's verdict:

| Class | Count | Detail |
|---|---|---|
| Weekend (Friday close → Sunday open) | All other gaps | — |
| Year-end holiday | 15 | 24 Dec – 2 Jan sessions |
| **Unexplained** | **4** | <ul><li>2018-01-31 14:00 → 2018-02-02 12:00: **45 missing hours**</li><li>2018-08-27 02:00 → 05:00: 2 missing hours</li><li>2018-09-03 07:00 → 11:00: 3 missing hours</li><li>2025-09-03 10:00 → 12:00: 1 missing hour</li></ul> |

**Per period**, using the frozen protocol, server clock:
- **Development** (2019-01-01 → 2023-09-01): 29,086 candles, excluding stubs; 0 unexplained gaps.
- **Out-of-sample** (2023-09-01 → 2026-11-01): 19,676 candles; 1 unexplained gap of 1 hour.

**Session-boundary irregularities.** These are not gaps, but they change the number of bars per week:

| Weeks (Fridays) | Weekly open, server clock | Last bar, server clock | Reading under GMT+0 |
|---|---|---|---|
| 2017-03-10 → 2017-05-05 (plus 03-03) | Sun 22:00 during US DST | Fri 21:00 (22:00 on 03-03) | The whole week is one hour late. That matches a clock of New York + 5, which tracks US DST, **not** GMT+0 |
| 2017-05-12 → late 2017 | Mon 00:00 | Fri 20:00 | Sunday-evening hours missing (117 bars a week) |
| 2018-11-16 → 2019-03-08 | Sun 21:00 during US standard time | Fri 21:00 | Opens one hour early, closes correctly (122 bars a week) |
| 2019-11-08 → 2020-02-14 | Sun 22:00 | Fri 20:00 during US standard time | Opens correctly, closes one hour early (120 bars a week) |
| **2020-02-21 → 2026-11-20** | Sun 21:00 / 22:00 | Fri 20:00 / 21:00 | **Every week matches GMT+0** in both US DST regimes |

## 6. Timestamp convention and confidence

**No server clock was declared,** because the server name has not been supplied. **The official status is therefore `UNKNOWN`.** No conversion to UTC was made.

**Hypothesis tests.** These are evidence only: each declaration was checked against the FX weekly close (the last H1 bar opens Friday 16:00 New York), and none was adopted.

| Declared clock | Weeks checked | Matching | Mismatches | Status / verdict |
|---|---|---|---|---|
| `UTC` (Exness's documented GMT+0) | 487 (35 US/EU transition weeks) | 465 | **22**: 10 in 2017-03/05 (last bar at 17:00 NY), 12 in 2019-11 → 2020-02 (at 15:00 NY) | `INCONSISTENT` → `TIMESTAMPS_INCONSISTENT` (exit 4) |
| `America/New_York` + 7 (the legacy MetaQuotes clock) | 487 | 0 | 487 | `INCONSISTENT` |
| `Europe/Athens` (EET/EEST) | 487 | 0 | 487 | `INCONSISTENT` |

**Confidence:**
- **High that the file is not** on a New York + 7 or Eastern European clock.
- **High that 2020-02-21 → 2026-11-20 is consistent with GMT+0.** That covers about 300 consecutive weeks, in both regimes and through every transition week.
- **Not established for the whole file.** The 2017 weeks fit a different clock. The 2018-19 and 2019-20 winters show session boundaries one hour off at one end only, which looks more like broker session settings than a clock change, but the file cannot settle it.

**What would settle it:**
- the server name;
- Exness's statement of the server time zone for the account's server;
- whether its historical bars were re-based at any point.

## 7. Sufficiency for the experiment

**The inspector's sufficiency check was `NOT_ASSESSABLE`,** because the timestamps are not established. Read provisionally on the server clock:

| Requirement | Finding |
|---|---|
| Warm-up of 660 H1 candles before 2019-01-01 | **Met in quantity.** About 10,000 true H1 candles fall between 2017-03-01 and 2018-12-31. The 360 daily rows do not count. The window before the first development decision includes the 2018-11 → 2019-01 weeks with the early open, plus stub bars |
| Development covered from its start | The first bar is 2019-01-02 00:00, the first trading session after New Year |
| Data beyond 2026-11-01 | Yes: the last bar is 2026-11-20 21:00 |
| Out-of-sample | Consistent with GMT+0 throughout; 1 unexplained 1-hour gap |
| The protocol's "data from 2016-01-01" | **Not met as H1.** It matters for D1, not H1: the H1 warm-up is only about 5.5 weeks |

## 8. Suitability for later conversion

**Not suitable as it stands**, for four reasons:
1. **Timestamps not established for the whole file.** The verdict is `CONFIRMATION_REQUIRED`, and the converter design refuses anything that is not `READY_FOR_CONVERSION`.
2. **The development period** (2019-01-01 → 2023-09-01) contains:
   - 137 Sunday 00:00 stub bars;
   - the 2019-11 → 2020-02 weeks whose close disagrees with GMT+0.

   Under the "never repair" rule these cannot be dropped or shifted silently.
3. **The first 360 rows are daily bars** in an H1 file.
4. **Symbol identity:** EURUSDc is a separate instrument from EURUSD, and the inspector does not yet record it.

**Possible routes, each needing your decision (none taken):**
- **(a) Supply the server name** and Exness's server-time statement. Then decide whether the 2017 and 2019-20 irregularities are accepted as session features or treated as defects.
- **(b) Re-export** from an account and server whose history is consistent. Check this file's behaviour against an EURUSD (non-cent) export from the same terminal.
- **(c) Approve explicit pre-conversion rules,** recorded in the dataset's provenance:
  - restrict the input to dates from 2020-02-21, which would move the development start;
  - and/or exclude the stub bars by a declared rule.

  Option (c) changes the frozen protocol or the data contract, so it needs a separate decision.

## 9. Method, outputs and what was not done

**Reports** were written outside `data/`, at `C:\Users\thato\JohannaResearch\history\reports\`:

| Report | Command | SHA-256 |
|---|---|---|
| `EURUSDc_H1.inspection.json` (official) | `scripts/inspect_history_export.py --symbol EURUSD --timeframe H1`, no clock declared | `22f32a7f50e9e6d0e8669880efb64d30780f60383aa0d6fcae9d99ab5f27dad2` |
| `EURUSDc_H1.hypothesis-UTC.inspection.json` | The same with `--source-timezone UTC --server-label "UNCONFIRMED (hypothesis test)"` | `656dc9360c0ef72e1454cad0185fd201babcd8651ea66726fbf80f9ca2e40c4a` |

**Diagnostics:**
- The stub bars, the daily rows, the session boundaries and the provisional gap classes come from read-only scripts on the raw server-clock values, run from the session scratchpad.
- The New York + 7 and Athens hypothesis runs were also made there.

**Tool observation:** running the CLI prints a harmless `SyntaxWarning` (invalid escape sequence `\e`) from a Windows path in the docstring of `scripts/inspect_history_export.py`. Not fixed: it is outside this inspection's scope.

**Not done:**
- no change to the CSV;
- nothing written, read or listed under `data/`;
- no conversion, import, replay or registration;
- no MT5, broker API, journal or production service accessed;
- no time-zone assumption adopted;
- no offset applied.
