# P6.2b.9 — Browser Connection Backlog Correction and Final Regression Validation

**Dates:** 2026-11-19 to 2026-11-20
**Scope:** one server-configuration change in `src/`, one new test file in `tests/`, and this report. Nothing has been deployed, and the change has not been run against the production backend.

## 1. Executive verdict

**PARTIAL**

- **The backlog correction works for the failure it targets.** With diagnostics enabled, I captured the intermittent page-load failures as they happened:
  - **With the old backlog (5):** live test servers refused 6 module connections, causing 3 page-heading timeouts.
  - **With backlog 64:** **0** refusals under the same conditions.
- **Acceptance target not met:**
  - **Python 3.13:** 3 of 3 official runs clean.
  - **Python 3.11:** 1 of 3 clean. Each of the two failing runs had one page-heading timeout.
- **Remaining cause:** a **second, separate mechanism**, `net::ERR_NO_BUFFER_SPACE`.
  - Chrome's own loopback connection fails before it reaches the server.
  - It occurred with both backlog values and was the only cause of the page-heading timeout in the backlog-64 diagnostic rounds.
  - The server setting cannot affect it, and I have not found its root cause (§2.4).
- **Another pre-existing defect found:** seven cost and risk tests fail for one hour every day, from 21:00 to 22:00 UTC (§2.5). The production behaviour is correct; the test assumptions are not. I made no change, because it is outside this brief.

## 2. Root-cause assessment

### 2.1 Confirmed facts

| # | Fact | Evidence |
|---|---|---|
| F1 | `ExclusiveWSGIServer` used the `socketserver` default backlog, `request_queue_size = 5` | Source inspection of `src/johanna/__main__.py` before the change |
| F2 | Every browser test serves the app through this production class | `tests/test_browser_smoke.py::_serve` builds `ExclusiveWSGIServer`; all other browser files import `_serve` |
| F3 | The page heading is drawn only by JavaScript (`render()` in `modules/pages.js`), even in the error state. A heading timeout therefore means the module graph never ran, `/api/dashboard` never answered, or the navigation never committed | Source inspection of `app.js`, `modules/pages.js` and `modules/data.js` |
| F4 | On this Windows machine, with 5 queued and the accept loop stopped, **6** simultaneous connects all succeed. Refusals start at 8 (genuine RST, `ConnectionRefusedError` after about 2 s). With 64, up to 64 succeed | §5.1 |
| F5 | **Directly captured (backlog 5):** in all four diagnostic page-heading timeouts, the page stayed on "Loading workstation state" with `window.state` undefined, because module requests to the **live** test server failed. The server's slowest request took 107 ms and none were still running | §5.3 |
| F6 | Of those four timeouts, three were `net::ERR_CONNECTION_REFUSED` (6 module requests) and one was `net::ERR_NO_BUFFER_SPACE` | §5.3 |
| F7 | **With backlog 64,** under identical diagnostic conditions, there were **zero** connection refusals by a live server. One page-heading timeout remained, caused by `ERR_NO_BUFFER_SPACE` | §5.3 |

### 2.2 Attribution

- **Connection-refused page failures: attributed to the listen backlog, with high confidence.**
  - A listening, idle, responsive server refusing connections is the signature of a full accept queue.
  - The refusals disappeared when only the backlog changed.
  - The comparison covers 6 diagnostic runs per configuration (12 runs) with the same conditions and instrumentation.
- **Still uncertain:**
  - I could not observe the queue depth at the instant of refusal.
  - A page-load pause experiment with one browser tab (§5.2) did **not** overflow backlog 5, because Chrome's limit of about 6 connections per host fits within Windows' effective queue of 6.
  - The exact load condition that pushes the queue past its limit in a full run is therefore inferred, not observed.

### 2.3 Correction to the P6.2b.8 report

The previous report's table said "6 simultaneous attempts → 5 connected, 1 refused". That probe connected **sequentially** with a 2 s client timeout. Truly simultaneous connects show that 6 fit and refusals start at 8 (F4). The mechanism is unchanged, but the margin was larger than previously stated.

### 2.4 Remaining mechanism: `net::ERR_NO_BUFFER_SPACE` (NOT RESOLVED)

- **What it is:** Chrome's connect fails locally with a socket-buffer error (Windows `WSAENOBUFS`), and the connection never reaches the server.
- **Occurrences (all 12 diagnostic runs):**
  - 3 with backlog 5;
  - 2 with backlog 64;
  - each in a different test and on a different request type (module, API, favicon);
  - one of each configuration caused a page-heading timeout.
- **Not plain ephemeral-port exhaustion:**
  - **dynamic port range:** 16,384 ports (49152–65535);
  - **sampled peak of `TIME_WAIT` sockets during full runs:** 6,293 (first, aborted attempt) and **6,525** (official runs), about 40% of the range.
- **Not addressable by the backlog:** the failure happens on the client side, before the server sees anything.
- **Probably the cause of the two official Python 3.11 failures.**
  - The official runs carried no diagnostics, as required for the established command, so this is **inferred** from the backlog-64 diagnostic rounds, where it was the only remaining cause.
  - It is not confirmed for those two specific failures.
- **Possible direction, not implemented and needing approval:**
  - Every dashboard request opens a new TCP connection, because the `wsgiref` handler speaks HTTP/1.0 without keep-alive. That connection churn is the likely pressure.
  - Reducing it would be an architecture change, outside this brief.
  - Root-causing `WSAENOBUFS` needs separate investigation.

### 2.5 Pre-existing, clock-dependent test failures (found during this phase; not changed)

- **Affected tests:**
  - `test_cost_evidence.py::test_negative_swap_uses_the_live_rate_and_rollover_events`;
  - `test_cost_evidence.py::test_usdjpy_swap_uses_the_price_dependent_point_value`;
  - `test_risk_corrections.py::test_real_rollover_schedule_is_used_from_the_evaluation_time`;
  - `test_risk_safeguards.py::test_commission_reduces_the_volume`;
  - `test_risk_safeguards.py::test_spread_is_counted_exactly_once`;
  - `test_risk_safeguards.py::test_volume_is_always_rounded_down`;
  - `test_risk_safeguards.py::test_remaining_daily_allowance_binds_when_lower`.
- **Failure window:** they fail whenever the suite runs between about **21:00 and 22:00 UTC** (winter time). They failed in every diagnostic round in that window, and also **without** the diagnostic plugin (`7 failed, 157 passed`, at 21:21 UTC).
- **Cause:**
  - H-2 swap counting uses the conservative window `[evaluated_at, max(entry_valid_until, evaluated_at) + max_hours]` (`cost_evidence.holding_window`).
  - Here `entry_valid_until` is the next H1 candle close (`risk_engine.py`, around line 1511).
  - In that hour, the window includes the 22:00 UTC rollover (17:00 New York), so one extra swap unit is charged. For example, `charge_units` is 8 instead of 7, and a zero-holding sizing shows a 5.7 swap.
- **Assessment:** the production behaviour is intended and conservative. The tests assume no rollover within the next hour. This is a test-determinism defect: the tests need a pinned evaluation clock.
- **Not changed:** these are Phase 4 risk tests, and this brief forbids touching risk construction or unrelated tests.
- **Consequence for these runs:** the official runs were scheduled outside that hour (06:35–07:07 UTC). That is disclosed here, not hidden. In that window, these tests are genuinely deterministic.

## 3. Server configuration change

`src/johanna/__main__.py`, class `ExclusiveWSGIServer`:

```python
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 64
```

The docstring was extended to explain the setting.

**Justification:**
- The default backlog of 5 left about 1 slot of headroom over the browser's connection pattern: 25 ES modules plus `app.js` and live polls, with up to about 6 parallel connections per host.
- Windows **refuses** (rather than delays) connections over the limit (F1, F4–F7).
- 64 is the value proposed in the brief. It is well below the Windows `SOMAXCONN` ceiling, costs only kernel queue entries, and changes nothing else.

**Unchanged:**
- request handling, threading (`ThreadingMixIn`, `daemon_threads`);
- port exclusivity (`allow_reuse_address = False`);
- the application lifecycle, frontend polling, timers and service behaviour.

## 4. Files changed

| File | Change | Reason |
|---|---|---|
| `src/johanna/__main__.py` | `request_queue_size = 64` and its docstring | The backlog correction |
| `tests/test_server_backlog.py` (new) | 4 tests, described below | Focused verification of the configured backlog on real servers |
| `docs/P629_BACKLOG_CORRECTION_AND_FINAL_VALIDATION_REPORT.md` (new) | This report | Required deliverable |

**The four new tests:**

| Test | What it checks |
|---|---|
| `test_the_server_class_configures_a_backlog_of_64` | The class attribute is 64 |
| `test_the_backend_construction_path_uses_the_configured_backlog` | `make_server(... server_class=ExclusiveWSGIServer, handler_class=LoggingRequestHandler)`, exactly as `main()` builds the server, yields backlog 64 with port exclusivity and daemon threads unchanged |
| `test_a_connection_burst_is_queued_not_refused_and_then_served` | 32 simultaneous connects to a real listening server with **no accept loop running** all succeed, and each is then answered 200 once serving starts. This checks the actual `listen()` configuration, not a constant |
| `test_concurrent_module_and_api_requests_all_succeed_then_shutdown_is_clean` | The real application: the page, `app.js`, the CSS, all 25 modules and 9 API calls, all at once. Every request returns 200 with a body, and the port refuses connections after shutdown |

**Negative control:** with the class backlog forced back to 5 (in a separate process, not in the repository), the burst test **fails**, with 27 of 32 connections refused, in 2.25 s.

**A defect I found and fixed in my own new test before the runs:** in that failing case, the test's cleanup called `server.shutdown()` without the serve loop running, which blocks forever. The test now calls `shutdown()` only after serving has started, so a regression fails the test promptly instead of hanging the suite.

No other repository file was modified. The P6.2b.8 polling-snapshot fix in `tests/test_browser_overlay.py` is preserved, and no assertion was weakened, removed or skipped. No timeouts were raised and no retries were added.

## 5. Server and backlog experiment results

All experiments ran from the scratchpad, using loopback, temporary servers and synthetic data.

### 5.1 Raw connections against the real class, accept loop stopped (simultaneous connects, 10 s client timeout)

| Simultaneous attempts | Backlog 5: connected / refused | Backlog 64: connected / refused |
|---|---|---|
| 4 | 4 / 0 | 4 / 0 |
| 5 | 5 / 0 | 5 / 0 |
| 6 | 6 / 0 | 6 / 0 |
| 8 | 5 / **3** | 8 / 0 |
| 12 | 5 / **7** | 12 / 0 |
| 27 | 5 / **22** | 27 / 0 |
| 64 | 5 / **59** | 64 / 0 |
| 70 | 5 / **65** | 64 / **6** |

- No attempt timed out.
- Every failure was a genuine refusal, after about 2.0 s.

### 5.2 Real Chrome page load with the accept loop paused for 3 s during module loading

| Backlog | Trials | Page rendered | JS loaded (of 26) | Failed resources |
|---|---|---|---|---|
| 5 | 10 (two variants of the pause) | 10/10 | 26 | 0 |
| 64 | 7 | 7/7 | 26 | 0 |

- Load time was about 3.25 s, confirming the pause took effect.
- With a single tab, Chrome's limit of about 6 connections per host fits within backlog 5. This experiment therefore **does not** reproduce the overflow. That is why the attribution rests on the in-run capture in §5.3, not on this experiment.

### 5.3 In-run capture: full suite with an observe-only diagnostic plugin

**Setup:**
- The plugin lives in the scratchpad and is not part of the repository. It records Chrome network failures, server request timings and page state on a heading timeout, and re-raises the original error unchanged.
- Each round ran both Python versions in parallel, as in the earlier failing batches.

**Backlog 5 (unchanged code):**

| Round | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | clean | 1 browser failure: `test_analysis_requests_never_overlap`, chart never reached LIVE; `ERR_NO_BUFFER_SPACE` on `/api/market/quotes` |
| 2 | 7 clock failures (§2.5) | 7 clock failures + **3 heading timeouts**: 2 caused by `ERR_CONNECTION_REFUSED` on modules (polling, navigation, status, risk), 1 by `ERR_NO_BUFFER_SPACE` on `state.js` |
| 3 | 7 clock failures | 7 clock failures + **1 heading timeout**: `ERR_CONNECTION_REFUSED` on `account.js` and `risk.js` |

**Backlog 64:**

| Round | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 7 clock failures + **1 heading timeout**: `ERR_NO_BUFFER_SPACE` on `account.js` | 7 clock failures |
| 2 | 7 clock failures | 7 clock failures |
| 3 | 7 clock failures (one further `ERR_NO_BUFFER_SPACE` on `favicon.ico`, harmless) | 7 clock failures |

**Network failures by configuration:**

| | Backlog 5 | Backlog 64 |
|---|---|---|
| `ERR_CONNECTION_REFUSED` from a **live** server | **6** (all modules; 3 failed tests) | **0** |
| `ERR_NO_BUFFER_SPACE` | 3 | 2 |
| Page-heading timeouts | 4 | 1 |

- Failures against servers that had already stopped (old pages polling a closed port) occurred in every run under both configurations. They are expected, and no test depends on them.
- **Normal operation verified:** server startup, browser navigation, concurrent module loading, API requests and server shutdown/cleanup were exercised by all 2,403 tests in every run and by the four focused tests in §4.

## 6. Repeated browser-test results (backlog 64)

**Setup:**
- 20 consecutive executions of the 24 targeted browser tests, on each Python version, with the versions running in parallel.
- The 24 tests are the two named tests plus every test that had a page-heading timeout in P6.2b.8 or P6.2b.9, with all their parameter cases. That gives 480 test executions per version.

| Python | Clean iterations | Failures | Total time |
|---|---|---|---|
| 3.11 | **20/20** | 0 | 1,140 s |
| 3.13 | **20/20** | 0 | 1,133 s |

**Tests included:**
- `test_repeated_toggling_adds_no_requests_timers_or_listeners`;
- `test_api_error_is_shown_and_other_pollers_continue`;
- `test_storage_failure_does_not_break_the_chart`;
- `test_provisional_is_labelled_and_restricted`;
- `test_r4_no_trade_shows_rule_and_the_t6_reason`;
- `test_overlay_is_off_by_default_and_charts_page_only`;
- `test_no_action_controls_and_no_execution_wording`;
- `test_zero_values_are_distinct_from_unavailable`;
- `test_labels_do_not_overlap_and_stay_inside_the_plot`;
- `test_invalid_and_unplottable_candles_are_reported_not_drawn_or_fatal`;
- `test_missing_malformed_unknown_and_new_keys`;
- `test_pinned_zone_labels_stay_below_the_status_label`;
- `test_inconsistent_payload_suppresses_phase2_only` (all cases);
- `test_status_label_is_drawn_last_opaque_and_inside_the_plot` (all cases).

## 7. Official full-suite runs

**Setup:**
- Command: `pytest -q -W error::SyntaxWarning -p no:cacheprovider tests`, with no plugins.
- Each round ran Python 3.11 (`.venv311`) and 3.13 (`.venv`) in parallel.
- Window: 2026-11-20, 06:35–07:07 UTC.

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | **2,403 passed**, 1 skipped (656.68 s) | **2,403 passed**, 1 skipped (651.18 s) |
| 2 | 2,402 passed, **1 failed**, 1 skipped (626.03 s): `test_browser_overlay_phase2.py::test_inconsistent_payload_suppresses_phase2_only[<lambda>-overlay symbol or timeframe differs0]`, "Timed out waiting for `.page-heading h1`" | **2,403 passed**, 1 skipped (612.19 s) |
| 3 | 2,402 passed, **1 failed**, 1 skipped (626.41 s): `test_browser_analysis.py::test_api_error_is_shown_and_other_pollers_continue`, "Timed out waiting for `.page-heading h1`" | **2,403 passed**, 1 skipped (617.92 s) |

- **The skip** in every run is the existing `tests/test_journal_store.py:107` ("POSIX chmod", not applicable on Windows).
- **Test count:** 2,403 = the previous 2,399 + the 4 new backlog tests.
- **Peak `TIME_WAIT` sockets** sampled during these runs: 6,525.

**Disclosure of an aborted attempt:**
- A first official attempt started at 22:01 UTC on 2026-11-19.
- Its round-1 logs were never written, and my run script then hung on its own sampler process, so rounds 2–3 never ran.
- None of its results is used or counted. The runs above are a complete fresh set.
- The table lists every official run made with the final code.

## 8. Ruff, formatting and Node checks

| Check | Result |
|---|---|
| `ruff check src tests scripts` | All checks passed |
| `ruff format --check src tests scripts` | 167 files already formatted. The first check flagged one line in the new `tests/test_server_backlog.py`, which I reformatted (whitespace only) |
| `node --check` on `src/johanna/web/app.js` and all 25 modules | 26 files, no errors |

## 9. P6.2b.8 structural-target and risk behaviour unchanged

- **Byte-identical files:** SHA-256 hashes taken before the change match afterwards for:
  - `analysis/targets.py` (shared contract);
  - `analysis/setups.py` (TC6);
  - `analysis/decision.py`;
  - `risk_engine.py` (Phase 4 target revalidation, gross/net 1:2 checks, missing-cost UNVERIFIED);
  - `analysis/features.py` (`DecisionParameters`);
  - `web/modules/polling.js`.
- **No other `src/` file changed:** none is newer than the P6.2b.8 implementation report, apart from `__main__.py` and bytecode caches.
- **Constants confirmed by inspection:**
  - `DECISION_VERSION = 2`;
  - `RISK_ENGINE_VERSION = 4`;
  - `RiskPolicy`: 0.5% per trade, 2% daily, minimum reward:risk 2.0, `manual_only`, `read_only`;
  - `COST_TERMS = CostTerms()` (empty, so UNVERIFIED).
- **Behavioural confirmation:** all contract, TC6, Phase 4 and risk tests passed in every official run on both versions.
  - These include `tests/test_structural_target_contract.py`, `tests/test_p628_phase4_targets.py` and the API 200-not-500 test.
  - The seven clock-dependent tests (§2.5) passed in all official runs.

## 10. Operational restrictions followed

- **Not accessed:** `data/`, the production journal, journal key, backups, WAL/SHM files, MT5, the broker, live market data and production APIs.
- **Backend:** not started, stopped or restarted. The running production backend process was seen only in a process listing and left untouched. **The change is not deployed:** the running backend still uses backlog 5 until you restart it.
- **Not done:** no migrations or maintenance, no service activation, no configuration change.
- **No change to:** `CostTerms`, risk policy, strategy parameters, trading safeguards, the structural-target contract, TC6, Phase 4, frontend polling or timers.
- **No Git commands** of any kind.
- **Scratchpad experiments and the diagnostic plugin** used loopback, synthetic data and temporary servers only. System queries were read-only (`netstat`, `netsh ... show`).

## 11. Remaining risks, limitations and recommended next step

1. **`ERR_NO_BUFFER_SPACE` page failures (unresolved).** These are a client-side Windows socket error, not ephemeral-port exhaustion. They are the likely cause of the two official Python 3.11 failures: inferred, not captured in those runs.
   **Recommended:**
   - a dedicated investigation phase (for example, per-process socket and non-paged pool monitoring during a full run);
   - and, separately, a decision on whether to reduce connection churn (HTTP keep-alive or fewer requests), which would be an architecture change needing your approval.
2. **Clock-dependent risk tests (§2.5).** They fail daily from about 21:00 to 22:00 UTC (and the hour shifts with US daylight saving).
   **Recommended:** a small, approved test-only change that pins the evaluation clock in those seven tests. Production behaviour is correct and should not change.
3. **Backlog attribution.** It rests on the in-run capture and the 5-versus-64 comparison (12 diagnostic runs). The exact queue depth at the moment of refusal was not observed.
4. **Production relevance.** The live backend uses the same class. The backlog fix takes effect only after you approve and perform a restart. This validation exercised temporary servers only.
5. **Acceptance status.**
   - **Met:** Python 3.13 3 of 3; targeted repeats 20/20 on both versions; ruff, format and node checks; P6.2b.8 unchanged.
   - **Not met:** Python 3.11 3 of 3 clean; "no intermittent page-load failures".

**Recommended next step:** review this report. If you approve, keep the backlog change, since it removes a confirmed failure mode that the live dashboard shares. Then decide whether to open a follow-up phase for `ERR_NO_BUFFER_SPACE` and the clock-pinning test fix. Do not deploy or restart until you explicitly approve.
