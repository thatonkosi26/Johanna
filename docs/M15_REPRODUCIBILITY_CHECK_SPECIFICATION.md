# M15 Six-Request History Reproducibility Check

## Purpose

This isolated diagnostic mode repeats six previously observed M15 position requests to assess whether their broad response outcomes are reproducible. It does not run the ordinary recent sample, the nine-position boundary probe, or the exponential/binary coverage search. It performs no retry and requests one bar per call.

The default report directory for `--reproducibility-check` is `artifacts/mt5-cost-evidence/m15-reproducibility-check/`. The existing modes retain their default output directories. An explicit `--output-dir PATH` overrides the mode-specific default; relative paths resolve from the repository root. `REPORT.md` is created exclusively and an existing report is never overwritten.

## Exact request matrix

Requests run sequentially in this order. Only a symbol already present and visible in the selected, verified running terminal is queried. The diagnostic does not select symbols or alter terminal state; requests for a symbol that is unavailable or not already visible are recorded as `NOT_REQUESTED`.

| Symbol | Timeframe | Position | Requested bars | Previous observed status |
|---|---|---:|---:|---|
| EURUSDc | M15 | 98,304 | 1 | NONEMPTY |
| EURUSDc | M15 | 106,496 | 1 | NONE |
| GBPUSDc | M15 | 65,536 | 1 | NONEMPTY |
| GBPUSDc | M15 | 73,728 | 1 | NONE |
| USDJPYc | M15 | 65,536 | 1 | NONEMPTY |
| USDJPYc | M15 | 73,728 | 1 | NONE |

Each rates request uses `copy_rates_from_pos(symbol, TIMEFRAME_M15, position, 1)`. There are no neighboring-position requests.

## Recorded fields

The report includes diagnostic capture time in UTC, terminal connection status, and the user-observed `max_bars_in_chart = 100000` setting explicitly marked as user-observed and not programmatically verified. For each requested observation it records:

- Exact symbol, timeframe, position, and requested bar count.
- Exact-symbol availability and existing visibility as read from symbol metadata; hidden symbols
  are not selected and their requests are `NOT_REQUESTED`.
- Response status: `NONEMPTY`, `EMPTY`, `NONE`, or `NOT_REQUESTED`.
- Returned bar count, timestamp in UTC, and timestamp validity.
- OHLC field presence and basic validity.
- Spread-field presence only; it is not treated as executable-side historical spread.
- MT5 error code and description for `NONE`, captured immediately after the failed API call.
- Per-request capture timestamp in UTC.
- Previous broad outcome and whether the new broad outcome matches it.

`EMPTY` and `NONE` remain distinct in all rows. `NONE` means the API returned no array (or raised an exception); it is not described as an empty result and does not establish absent broker history.

## Classification

- **REPRODUCIBLE:** all six new broad outcomes match the earlier outcomes.
- **PARTIALLY REPRODUCIBLE:** one or more, but not all, broad outcomes match.
- **NOT REPRODUCIBLE:** none match.
- **INCONCLUSIVE:** a request was not made, the result set is incomplete or malformed, a `NONEMPTY` result is not exactly one valid bar, an `EMPTY` count is invalid, or a `NONE` result lacks an error code needed to characterize the failure.

For broad comparison, `NONEMPTY` is success; `EMPTY` and `NONE` are failures to return a bar. Their detailed response types and error information remain separate in the evidence table. A repeated `NONE` can reproduce the prior broad failure status, but its error code does not identify why the API call failed. A reproducible result is not evidence that Max bars in chart caused the outcome.

## What the diagnostic can establish

It can establish the response category and returned-row quality for these six exact symbol/position pairs at the time of the run, subject to terminal connection and symbol visibility. It can assess whether the previous broad success/failure outcomes recur.

## What it cannot establish

It cannot establish continuous history between sampled positions, the oldest available broker history, the reason for a `NONE` response, whether terminal synchronization/cache or a broker restriction caused a failure, or whether the Max bars setting governs the Python API requests. It does not approve data for M15 replay or production cost assumptions.

## Execution authorization boundary

Implementation and mocked local tests do not authorize execution. Running this mode attaches only after the already-running-terminal guard, then calls `terminal_info()` and exact-symbol metadata APIs followed by the six specified one-bar history requests. It does not call account-information APIs or select symbols. Even read-only historical requests may interact with terminal history state; a separate explicit user instruction is required before a real run. The diagnostic must not be used to change terminal settings, refresh charts, export data, access accounts, or enable replay/trading.
