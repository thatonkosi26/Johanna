# M15 Historical Coverage Probe Failure Investigation

**Investigation date:** 2026-12-07  
**Verdict:** **PARTIALLY IDENTIFIED**  
**Scope:** Read-only review of the diagnostic, focused tests, supplied diagnostic report, and locally installed MetaTrader5 package files. No MT5 API was called.

## 1. Executive summary

The coverage failure's underlying MT5/terminal cause is **not identified** by the available local evidence. The diagnostic report records 18 coverage-probe requests and error code `-1` for each of the three exact symbols. In the locally installed MetaTrader5 5.0.6231 Python package, `-1` is named `RES_E_FAIL` and commented as “generic fail”; `-4` is separately named `RES_E_NOT_FOUND` and commented as “no history.” Therefore `-1` does not establish that older history is absent.

The diagnostic's immediate failure handling is coherent: it distinguishes a `None` result (an API failure path) from an empty array (a successful query with no bar), and calls `last_error()` immediately after the failed query, before another MT5 API call. The main confirmed diagnostic limitation is that a probe error discards the last successfully sampled position and its timestamp. Given 18 calls and the current probe sequence, the code reaches positions 1 through 65,536 with nonempty results and then fails at position 131,072. The report does not retain or show the timestamp returned at position 65,536, so it supplies no dated lower bound.

The report does establish recent sample availability: each symbol returned 2,000 rows from a bounded request starting at position 1, with ordered timestamps and valid basic OHLC according to the diagnostic. That does not establish deeper history coverage. The `1,048,576` cap is an implementation safety bound, not a locally documented API limit or evidence of available history; the observed error stopped the search before the cap.

## 2. Exact failing execution path

For each symbol, `inspect_symbol()` first requests the recent sample with:

```text
copy_rates_from_pos(symbol, TIMEFRAME_M15, 1, 2000)
```

If that returns rows, it invokes `_coverage_probe()`. That function makes single-bar requests using:

```text
copy_rates_from_pos(symbol, TIMEFRAME_M15, position, 1)
```

The position sequence is exponential: `1`, then `2`, `4`, `8`, and so on. A nonempty response advances the last known position. An empty response ends the exponential search and starts a binary search between the last nonempty and first empty positions. A `None` response or caught exception terminates the probe as `INCONCLUSIVE`.

The code increments `probe_count` before each call. On a `None` response (including a caught exception), it calls `_error_code()`, which invokes `mt5.last_error()`, and immediately returns. No other MT5 method is called between the failed `copy_rates_from_pos()` call and `last_error()`.

The reported 18 calls align with nonempty responses at positions 1 through 65,536 followed by the 18th request at position 131,072 returning `None`. This follows from the implemented call sequence and early-return behavior. The diagnostic does not record each position, individual response lengths, or the timestamp of the last nonempty probe, so the report cannot independently audit that sequence after the fact.

### Result handling

- Nonempty array/list: treated as one available bar; probe continues.
- Empty array/list: treated as a successful boundary indication; binary search may follow.
- `None`: treated as an API failure; error code is read and status becomes `INCONCLUSIVE`.
- Exception: caught and treated like `None`; `last_error()` is then read.

Consequently, this implementation does not misclassify the observed `None` plus `-1` as a valid empty-history boundary. It also cannot distinguish a transport/internal failure, request limitation, unsynchronized history, or another condition when all it receives is a generic error.

## 3. MT5 API semantics established from local evidence

### Established locally

- `pyproject.toml` declares the optional Windows dependency as `MetaTrader5>=5.0.45`.
- The local environment contains MetaTrader5 Python package version `5.0.6231`.
- Its package `__init__.py` defines `TIMEFRAME_M15 = 15`.
- The same file labels `RES_E_FAIL = -1` as “generic fail” and `RES_E_NOT_FOUND = -4` as “no history.” This is evidence that `-1` is not the package's explicit no-history code; it is not evidence of the precise cause of this particular failure.
- The Python package imports API functions from the compiled `_core` extension. Local source/docs inspected here do not contain a callable implementation or a detailed `copy_rates_from_pos` reference.
- Johanna's existing adapter uses `copy_rates_from_pos(symbol, timeframe_code, 1, count)` for completed bars and `0` when including the current bar (`src/johanna/adapters/mt5.py`, `read_bars`).
- `tests/fake_mt5.py` synthesizes bars from `start` and timeframe. It is a test model, not proof of the real package's indexing or error behavior.

### Unknown from local evidence

- Whether the installed API formally defines `start_pos` as zero-based, one-based, or with any special endpoint behavior. The adapter's use of `1` for closed bars suggests a project convention but does not prove the external API contract.
- The maximum supported `start_pos`, if any.
- Whether a large position may trigger history synchronization/download, fail due to a terminal limit, or return a different result depending on cache/server state.
- Whether an empty array at an old position is guaranteed to mean the true oldest available bar rather than a terminal-accessible boundary.
- The full semantic distinction and triggering conditions among `RES_E_FAIL`, `RES_E_NOT_FOUND`, and other errors for this operation.

The package metadata points to external documentation, but external sources were not consulted under this task's restrictions. No undocumented behavior is asserted here.

## 4. Recent sample versus coverage probes

The successful request begins at position 1 and asks for 2,000 rows in one call. The coverage search asks for one row at progressively larger positions. Those are materially different requests: the recent range is known to be within the returned history, while the later probes test increasingly remote positions and may encounter terminal/API behavior not exercised by the sample request.

The report shows 2,000 recent M15 rows for each symbol, spanning approximately one month, with the recorded quality checks passing. It shows 18 coverage requests per symbol and `-1` at the probe failure. Since `-1` is locally labeled generic failure, a successful recent query and failed old-position query can coexist without proving that the broker lacks older history.

The position cap of 1,048,576 is only a defensive algorithm bound. It is not reached in the reported runs, and local package evidence does not establish that it is an MT5-supported maximum or a meaningful history-depth target.

The existing report contains no oldest verified timestamp. The control flow implies successful one-bar results through the preceding position (65,536) before request 18 failed at 131,072, but the probe discards that last successful timestamp when it returns `INCONCLUSIVE`. The successful recent 2,000-bar sample itself is dated in the report, but it is not the deepest successful coverage point. Therefore the current report supports recent-sample availability but provides no usable dated lower bound for deeper history.

## 5. Root-cause hypotheses

| Hypothesis | Classification | Evidence and limits |
|---|---|---|
| `-1` proves the symbol has no older M15 history | **NOT SUPPORTED** | Local package labels `-1` generic failure and `-4` no history. The reported operation returned an error, not a successful empty result. |
| Probe mishandles `None` versus empty results | **NOT SUPPORTED** | The code distinguishes `None` from an empty sequence. `None` becomes `INCONCLUSIVE`; an empty sequence is the boundary-search signal. The actual meaning of a real API empty sequence remains unknown locally. |
| `last_error()` was overwritten by another MT5 call | **NOT SUPPORTED** | The error code is queried immediately after the failing rates request; no intervening MT5 API call appears in that path. |
| NumPy structured-record access caused the probe error | **NOT SUPPORTED** | Probe handling only checks whether the returned result is `None` or empty before reading the record timestamp. `_field()` supports structured records; an array of rows would be nonempty regardless. The recorded `-1` is retrieved from the API after `None`, not generated by timestamp field extraction. |
| Very large historical position caused request rejection or internal failure | **POSSIBLE** | The failure occurs on the 18th exponential request, which by the current sequence is position 131,072. Local API documentation does not establish a supported position range or explain the error. |
| Terminal history availability, synchronization, or configured chart-history limit caused the failure | **POSSIBLE** | These can differ between the recent sample request and old-position probes, but no terminal state/settings were inspected and `-1` is generic. |
| Broker/server restriction caused the failure | **UNKNOWN** | No local evidence attributes the generic error to the broker/server. The diagnostic did not distinguish broker policy from terminal/API failure. |
| The diagnostic loses the last successful probe timestamp on failure | **CONFIRMED** | `_coverage_probe()` returns immediately on a `None` result with only status, probe count, and error codes; `known` and the timestamp from its successful request are not included. |

No root cause for the MT5 `-1` failure is identified. The confirmed result is a reporting limitation in the diagnostic, not an explanation of the API failure.

## 6. What the diagnostic can and cannot establish

### Can establish from the supplied run report

- Each exact symbol returned 2,000 recent M15 records from the request starting at position 1.
- The report's sample timestamps, ordering, duplicates, elapsed gaps, OHLC checks, and spread-field observations describe those returned records.
- Each coverage probe terminated inconclusively after 18 calls with `-1` recorded.

### Cannot establish from the supplied run report

- That older history is absent from the terminal or broker.
- A dated oldest-available timestamp or a dated deeper-history lower bound.
- Why the API returned `-1` at the failing request.
- The supported range/index semantics for the installed API from local evidence alone.
- Whether a successful empty response would represent the broker's true earliest history rather than a terminal/cache/configuration boundary.
- Whether any available data is approved or suitable for M15 replay or production cost assumptions.

## 7. Smallest recommended next diagnostic step

First, a code-only follow-up can preserve the last successful probe position and timestamp whenever a later request returns `None`, while keeping the final coverage status `INCONCLUSIVE`. That would make the already attempted search auditable without treating the error as a boundary. No MT5 interaction is needed for that change, but it is outside this investigation's read-only scope and requires a separate implementation request.

To distinguish the leading runtime hypotheses, the smallest useful MT5-dependent follow-up would be a separately authorized, bounded diagnostic that records (for one exact symbol initially) each `start_pos`, result category (`None`, empty, one row, exception), and immediate numeric `last_error()` code, plus a repeated recent request and a small sequence of nearby positions around the last successful position. It must avoid printing account/server identity and must not export or persist OHLC beyond the minimum timestamps needed. This would help separate a transition at a particular old position from a general failure, but a generic `-1` may still require local terminal history/cache/settings inspection. No such diagnostic was run or authorized here.

## 8. Safety and scope confirmation

This investigation was limited to local source, tests, documentation, the supplied diagnostic report, and locally installed package files/metadata. It did not launch, initialize, connect to, or interact with MT5; make network/broker requests; request or export market data; access account history; run a replay; change configuration or production state; run tests; or use Git. Only this investigation report was created.
