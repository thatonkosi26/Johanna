# M15 Historical Coverage Boundary Investigation

**Investigation date:** 2026-12-07  
**Verdict:** **PARTIALLY IDENTIFIED**  
**Scope:** Read-only inspection of local code, tests, docs, and supplied M15 diagnostic reports. No MT5 interaction was performed.

## 1. Executive summary

The failure cause is not confirmed. A prior local terminal-verification record dated 2026-11-12 captured the terminal's “Max bars in chart” value as **100,000**. The M15 diagnostic later returned a sampled bar at position 65,536, then received `None` with error `-1` at position 131,072 for all three symbols. Those positions straddle the previously recorded setting, making the maximum-bars limit the leading hypothesis. It is not proof: the setting may have changed, and local evidence does not establish that `copy_rates_from_pos` is capped by this setting in precisely this way.

The diagnostic's local result establishes successful individual samples at the reported positions and failed requests at another position. It does not establish continuous availability between samples, the true oldest history, or the broker's total history depth. The exact API position semantics and upper supported position remain unknown from the installed package's local documentation.

## 2. Successful and failed probe evidence

The supplied rerun report records, for each symbol:

| Symbol | Last successful sampled position | Returned timestamp UTC | First failed sampled position | Response | Error |
|---|---:|---|---:|---|---|
| EURUSDc | 65,536 | 2024-04-18 22:30 | 131,072 | `None` | `-1`, “Terminal: Call failed” |
| GBPUSDc | 65,536 | 2024-04-18 22:30 | 131,072 | `None` | `-1`, “Terminal: Call failed” |
| USDJPYc | 65,536 | 2024-04-18 22:45 | 131,072 | `None` | `-1`, “Terminal: Call failed” |

The same report records 2,000 recent M15 rows per symbol from a separate request starting at position 1. Those recent samples passed the report's ordering, duplicate, OHLC, and spread-field checks. They do not diagnose why the older-position request failed.

The local installed MetaTrader5 Python package labels `RES_E_FAIL = -1` “generic fail” and `RES_E_NOT_FOUND = -4` “no history.” Thus the reported `-1` is not evidence that history is absent. The diagnostic captures `last_error()` immediately after a `None` result, with no intervening MT5 call. An empty result is tracked separately from `None`.

## 3. Existing request path and API semantics

The history-availability script requests the recent sample using:

```text
copy_rates_from_pos(symbol, TIMEFRAME_M15, 1, 2000)
```

Its coverage probe requests one bar at each sampled position using:

```text
copy_rates_from_pos(symbol, TIMEFRAME_M15, position, 1)
```

The probe's existing exponential sequence reached the sampled positions 1, 2, 4, ..., 65,536, then 131,072. It recorded the last successful row and timestamp separately from the failed response. These observations do not assert that positions between them are populated.

Local evidence establishes that the installed wrapper exposes `TIMEFRAME_M15`, and local project code uses start position 1 for completed bars and 0 when it includes the current bar. The Python package delegates callable implementations to a compiled `_core` extension. No detailed `copy_rates_from_pos` reference is present in the inspected local documentation. Therefore these remain **unknown locally**:

- The authoritative zero-based/one-based position definition and any endpoint nuance.
- The maximum supported position and any request-size or position limits.
- Whether an empty array at a sampled old position means broker history ended, terminal history is not loaded, or a configured terminal limit was reached.
- Whether terminal history synchronization or cache state changes these results.

The call pattern in the diagnostic is observed in source; API behavior beyond what local code/tests demonstrate is not assumed.

## 4. Maximum-bars setting

### Local evidence

- `docs/JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md` directs a user to inspect *Tools → Options → Charts → Max bars in chart* and recommends “Unlimited” or a large value when preparing an export. This is an existing project instruction, not a claim about the Python API's exact request semantics.
- `scripts/verify_exness_sessions.py` reads `info.maxbars` from `mt5.terminal_info()` and records it as `terminal_maxbars` in its output.
- The local terminal-verification evidence dated 2026-11-12 recorded a value of **100,000**. This report omits associated account and server identifiers.
- Johanna's shared adapter allowlist `TERMINAL_FIELDS` includes `connected`, trade flags, and build, but not `maxbars`. The M15 diagnostic currently reads only terminal connectivity from `terminal_info()`.

### Assessment

The maximum-bars setting is safely inspectable through the existing terminal UI at *Tools → Options → Charts → Max bars in chart*. That is a read-only user action if the value is only viewed; do not change it or restart the terminal as part of this investigation.

The setting is also exposed as `terminal_info().maxbars` in existing project code, but retrieving it programmatically requires a live MT5 connection. That operation is outside this investigation and requires separate explicit authorization. The prior value is from 2026-11-12, not a current setting check.

The two probe positions straddle the previously recorded 100,000 setting. The alignment is suggestive, but not conclusive: the exact API position semantics and the interaction between this setting and the Python bar-copy function are not established by local documentation. The setting is therefore **likely relevant**, but not confirmed as the cause.

## 5. Ranked hypotheses

| Hypothesis | Classification | Evidence and limitation |
|---|---|---|
| The terminal's Max bars in chart limit is involved | **LIKELY** | Prior local evidence records 100,000; successful position 65,536 is below it and failing 131,072 is above it. Value may have changed, and local docs do not prove this API's exact relationship to the setting. |
| All symbols independently lack history at the same date | **POSSIBLE, less likely** | The same request position fails for all symbols, while timestamps at position 65,536 differ by 15 minutes for USDJPYc. A shared terminal-side constraint is a simpler explanation, but broker-side common limits are not excluded. |
| Request position or API limit causes a generic failure | **POSSIBLE** | The first reported failure is at 131,072. No local API reference establishes a maximum supported position. Its alignment above the prior 100,000 setting prevents isolating this hypothesis. |
| Terminal history synchronization/cache or local availability causes failure | **POSSIBLE** | Recent bars are available and remote sampled positions fail. The reports do not record synchronization state, cache state, or terminal history limits. |
| `-1` proves no older broker data exists | **NOT SUPPORTED** | The installed package labels `-1` generic failure; it separately labels `-4` as no history. |
| NumPy structured-record parsing or the reporting code caused the request failure | **NOT SUPPORTED** | The coverage probe receives `None` before timestamp parsing. The successful 65,536 record is parsed and reported. |

No root cause is confirmed.

## 6. Proposed intermediate-position diagnostic

If separately authorized, issue one single-bar M15 request per listed position and symbol, preserving the existing successful/failed reference observations in the report:

```text
65,536
73,728
81,920
90,112
98,304
106,496
114,688
122,880
131,072
```

For each result, record the requested position; response category (`NONEMPTY`, `EMPTY`, or `NONE`); immediate numeric error code and available description for `NONE`; returned timestamp UTC when present; timestamp validity; and basic M15 OHLC validity. Do not call `last_error()` after an empty response as if it were an API failure. A successful point sample proves only that a row was returned at that requested position; it does not prove continuity to adjacent positions. Do not label a failed position as the oldest available history.

The proposed steps are 8,192 positions apart and include both existing references. They can reveal whether responses change near the prior 100,000 setting, but cannot by themselves identify the responsible mechanism or establish continuous coverage.

## 7. Next actions requiring separate authorization

No MT5 operation was performed here. The following are separate future actions:

1. **Manual setting check:** the user may view *Tools → Options → Charts → Max bars in chart* in the already-open terminal and report the value, without changing it. No agent terminal interaction is needed for this option.
2. **Programmatic setting check:** explicitly authorize an isolated read of `mt5.terminal_info().maxbars` from the intended already-running terminal. This requires terminal discovery, MT5 initialization/attachment, and a terminal-info request; it must not change settings, restart MT5, or include account/server details in output.
3. **Intermediate probe run:** separately authorize the bounded per-symbol, single-bar requests at the nine positions above, including MT5 initialization/attachment and immediate `last_error()` capture only after `None`/exception failures. Do not combine this with full-history collection or export.

The safest next distinction is the manual view-only setting check first. If the current value is still 100,000, that strengthens the maximum-bars hypothesis; it still does not prove API semantics. The intermediate probe run can then be separately authorized if needed.

## 8. What the evidence establishes and leaves unknown

**Established:** the latest report records recent 2,000-row samples, successful isolated historical samples at position 65,536, and `None`/`-1` failures at 131,072 for each exact symbol. A prior local terminal report recorded Max bars in chart as 100,000. Existing project code reads the `maxbars` field from `terminal_info()`.

**Not established:** the current terminal max-bars value; whether that setting limits this API call; authoritative position indexing/range semantics; why the terminal returned “Terminal: Call failed”; continuous availability between sampled positions; the oldest accessible candle; or the broker's total M15 history.

This is an availability-boundary investigation only. It does not approve history for replay or production cost assumptions.

## 9. Safety and scope confirmation

Only local repository files and the supplied reports were inspected. This work did not launch, initialize, connect to, or interact with MT5; request historical data; make a network call; run the diagnostic or tests; change terminal settings; access account history; modify application or production state; install dependencies; or run Git. Only this report was created. Sensitive account and server identifiers from older local evidence are intentionally omitted.
