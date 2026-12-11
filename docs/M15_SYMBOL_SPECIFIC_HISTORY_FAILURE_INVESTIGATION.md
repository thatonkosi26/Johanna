# M15 Symbol-Specific History Failure Investigation

**Investigation date:** 2026-12-07  
**Verdict:** **PARTIALLY IDENTIFIED**  
**Scope:** Read-only inspection of the boundary report, prior investigation, source, tests, adapter, local configuration, and repository documentation. No MT5 API was called.

## 1. Executive summary

The observed failures are symbol-specific, but their underlying cause is not identified. EURUSDc returned valid bars at sampled positions through 98,304 and `NONE` at 106,496 through 131,072. GBPUSDc and USDJPYc returned a valid bar at 65,536 but `NONE` at every sampled position from 73,728 onward. Every recorded `NONE` included error `-1`, “Terminal: Call failed.”

The user-observed `max_bars_in_chart = 100000` may be related to EURUSDc's sampled transition around that value. It is not a sufficient explanation for the three-symbol pattern: GBPUSDc and USDJPYc fail at 73,728, below 100,000. The terminal setting's relationship to these Python API requests remains unproven. `NONE` is an API failure response in this diagnostic, not an empty result and not evidence that the broker has no older history.

The diagnostic confirms exact-symbol metadata before probing and temporarily selects a symbol only if it was not already visible, restoring it afterward. It does not observe per-symbol history synchronization/cache state. No evidence distinguishes symbol-specific history depth from terminal synchronization, request semantics, or other terminal/API constraints.

## 2. Observed evidence

The saved report `artifacts/mt5-cost-evidence/m15-boundary-probe/REPORT.md` is the authoritative observation for this investigation. It records the user-confirmed setting as **USER-OBSERVED CURRENT TERMINAL SETTING**; the diagnostic itself did not read or verify that setting.

| Symbol | Successful sampled positions and UTC timestamps | `NONE` sampled positions |
|---|---|---|
| EURUSDc | 65,536 — 2024-04-18 23:00; 73,728 — 2023-12-19 16:00; 81,920 — 2023-08-22 07:00; 90,112 — 2023-04-24 23:00; 98,304 — 2022-12-26 16:00 | 106,496; 114,688; 122,880; 131,072 |
| GBPUSDc | 65,536 — 2024-04-18 23:00 | 73,728; 81,920; 90,112; 98,304; 106,496; 114,688; 122,880; 131,072 |
| USDJPYc | 65,536 — 2024-04-18 23:15 | 73,728; 81,920; 90,112; 98,304; 106,496; 114,688; 122,880; 131,072 |

All returned rows are reported as one bar with valid timestamp, OHLC fields, and OHLC values. All `NONE` responses show error `-1: Terminal: Call failed`. There were no `EMPTY` responses in this run. The overall classifier verdict is `INCONCLUSIVE`, appropriately reflecting the API errors and mixed symbol outcomes.

These are isolated position samples. A successful result at a position does not prove that intervening positions or all more-recent positions form a continuous available history range.

## 3. Code-path findings

### Terminal discovery and connection

The diagnostic parses CLI arguments and checks the selected report path for collision before terminal-related work. It then calls Johanna's `find_running_terminal()` using the optional configured path. If that check succeeds, it imports the MetaTrader5 module and calls `initialize()` with the verified full path. It verifies `terminal_info().connected`. It does not call `account_info()`.

### Symbol selection and history requests

For each exact configured symbol, `probe_boundary_symbol()` calls `symbol_info()` and verifies the returned name exactly matches the requested name. If the symbol is not visible, it calls `symbol_select(symbol, True)` before querying and attempts `symbol_select(symbol, False)` in `finally`. If the symbol is absent or cannot be selected, the requested positions are recorded as `NOT_REQUESTED`.

For a selectable symbol it sends exactly one request for each configured position:

```text
copy_rates_from_pos(symbol, TIMEFRAME_M15, position, 1)
```

The timeframe constant is M15. No recent-sample request or exponential coverage probe is run in boundary mode. Nonempty structured records are read using the NumPy structured-field handling; the first returned row supplies the timestamp and OHLC fields. Results are categorized as `NONEMPTY`, `EMPTY`, or `NONE`. A Python exception is represented as `NONE` with its exception type included in the result.

For a `None` response or exception, `_last_error()` calls `last_error()` immediately; no other MT5 API call intervenes. The numeric error and available description are preserved. An empty array is recorded separately as `EMPTY` and does not trigger `last_error()`.

### What the current implementation distinguishes

- **Exact symbol absent / unselectable:** yes, reported as `NOT_REQUESTED`; no rate request is made.
- **Nonempty response:** yes, with row count, timestamp validation, OHLC presence/validity, and spread-field presence.
- **Empty response:** yes, distinct from `NONE`.
- **`None` or exception:** yes, reported as `NONE`, with immediate error capture and exception type where applicable.
- **History unsynchronized versus request beyond available history versus another terminal/API failure:** no.
- **Current per-symbol cache or synchronization state:** no.
- **Continuous history between sampled positions:** no.

Symbol selection is not a synchronization check. The diagnostic has no separate signal that says whether a series is synchronized or why the rates API failed.

## 4. MT5 API behavior established locally

The installed local MetaTrader5 package's Python module delegates API functions to a compiled `_core` extension. Inspected local package files do not provide a detailed `copy_rates_from_pos()` function reference. Therefore, the full external API contract is **not established from local documentation**.

Local Johanna code maps M15 to `TIMEFRAME_M15`. The adapter uses start position `1` for a request excluding the current bar and `0` when including it. This is existing project usage, not independent proof of all API indexing semantics. The diagnostic applies the supplied `position` directly and requests a count of one.

Local package constants label `RES_E_FAIL = -1` as “generic fail” and `RES_E_NOT_FOUND = -4` as “no history.” Thus `-1` does not establish that no history exists. The exact conditions that produce `None`, an empty structured array, or this generic failure for a large historical position remain unknown locally. Local mock tests validate Johanna's handling and argument construction; synthetic mock behavior does not establish real terminal behavior.

The diagnostic captures the last error immediately after a failed request. There is no observed error-overwrite gap in its per-position request path.

## 5. Hypotheses and evidence

| Hypothesis | Assessment | Evidence and limits |
|---|---|---|
| A single 100,000 Max bars threshold explains all symbols | **NOT SUPPORTED as a complete explanation** | EURUSDc's sampled responses change between 98,304 and 106,496, around the user-observed value. GBPUSDc and USDJPYc already return `NONE` at 73,728, below it. A setting interaction with symbol-specific history state is not excluded. |
| Symbol-specific accessible history depth or state contributes | **LIKELY** | The same terminal, timeframe, request size, and probe positions produced materially different results by symbol. The run does not expose whether this difference is history depth, cache, synchronization, or another symbol-specific factor. |
| Symbol-specific terminal history caching/synchronization contributes | **POSSIBLE** | The outcomes differ by symbol and no synchronization state was recorded. No direct cache/sync evidence is present. |
| `copy_rates_from_pos()` position semantics or a request constraint contributes | **POSSIBLE** | All requests use one bar and positions in the same sequence, but local function documentation does not establish the supported position range or behavior at old positions. |
| Symbol visibility/selection state explains the pattern | **POSSIBLE, weakly supported** | Source verifies exact symbol metadata and only selects when hidden, then attempts restoration. The report does not include initial visibility or selection outcomes. Selection does not establish history synchronization. |
| `-1` proves unavailable broker history | **NOT SUPPORTED** | Local package labels `-1` generic failure, and all observed responses were `NONE`, not `EMPTY`. The diagnostic cannot attribute the failure to the broker. |
| Error handling overwrote the original failure | **NOT SUPPORTED** | `last_error()` is called immediately after `None`/exception, with no intervening MT5 call. |

No cause is confirmed. Symbol-specific accessible history/state is the leading explanation category, but it cannot yet be narrowed to broker history, terminal cache/synchronization, symbol state, or request behavior.

## 6. Unknowns and limitations

- Whether `start_pos` is formally zero-based and the precise position semantics for this installed package.
- Whether the API has a supported old-position limit or how `max_bars_in_chart` constrains `copy_rates_from_pos()`.
- Whether any symbol's historical series was still synchronizing when the probe ran.
- Whether failed positions represent no terminal-accessible bar, request failure, local cache state, or another API/terminal condition.
- Whether a retry would produce the same result or cause terminal-side history synchronization/download.
- Whether older history exists on the broker/server beyond what these terminal requests returned.
- Whether rows between successful sampled positions are present.

The existing report's timestamp and quality fields describe only returned point samples. The report cannot establish the broker's oldest history or replay-ready continuity.

## 7. Recommended smallest safe follow-up

Start with passive local/report review only: preserve this report and the user-observed setting as separate inputs. There is no additional local field in the current diagnostic that can explain a `NONE` result, and another code-only review cannot distinguish terminal/runtime state.

To test reproducibility, the smallest useful next runtime check—**requiring separate explicit authorization**—is to repeat only the nearest known successful/failed position pairs for each symbol, using the same already-connected terminal and exact single-bar M15 request:

| Symbol | Successful reference | Failed reference |
|---|---:|---:|
| EURUSDc | 98,304 | 106,496 |
| GBPUSDc | 65,536 | 73,728 |
| USDJPYc | 65,536 | 73,728 |

For each of these six observations, record only symbol, position, response category, count, timestamp/validity and OHLC validity; call `last_error()` immediately after `None`/exception. Do not query account details, change Max bars, refresh charts, or export the returned bars. Require the exact symbols to already be visible; if not, stop rather than selecting them. This repeats API calls and requests historical data, and the terminal may synchronize/cache history as a side effect; it therefore needs user authorization despite being read-only at the trading level. A repeat can assess reproducibility but still cannot prove continuity or distinguish broker depth from a generic terminal/API failure.

If those repeated pairs are stable, a separately authorized, explicitly scoped set of intermediate positions can then locate where each symbol's response changes. Do not treat a position transition as causation or a continuous-history boundary.

## 8. Authorization boundaries and activity confirmation

Any future `initialize()` attachment to the already-running terminal, symbol metadata query, symbol selection, `copy_rates_from_pos()` request, or `last_error()` request is an MT5 interaction and requires separate authorization for that specific diagnostic. This investigation did not perform any of them. No chart refresh, setting change, account-information read, data export, dataset collection, replay, or production-state change occurred. No source/tests were changed, no dependencies installed, and no Git commands were run. Only this report was created.
