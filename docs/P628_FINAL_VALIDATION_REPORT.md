# P6.2b.8 — Browser Test Stabilisation and Final Regression Validation

**Date:** 2026-11-19
**Scope:** test stabilisation and validation only. I did not modify any source code, polling behaviour, structural-target contract, TC6, Phase 4 or risk policy.

## 1. Executive verdict

**PARTIAL**

- **Failure A (polling snapshot race):** cause **confirmed** and **fixed** with a test-only change. The fixed test passed 40 of 40 repeated runs (20 per Python version) and was never among the full-suite failures. A controlled experiment shows it still detects a real extra timer, listener or request.
- **Failure B (`backend_unreachable`):** passed 40 of 40 repeated runs and was never among the full-suite failures. Its exact trigger was **not caught in the act**.
- **One remaining intermittent family stops the verdict being PASS:** a page that never renders ("Timed out waiting for `.page-heading h1`"). It recurred across different browser tests on both Python versions.
  - The underlying mechanism is **confirmed** on this machine: the server's listen backlog is 5, and Windows refuses additional simultaneous connections. That it caused these particular failures is **suspected (strongly)**, not confirmed (§2.3).
  - The fix is a production server setting, so **I didn't implement it**, as the brief required.
- **Final batch:** Python 3.13 clean 3 of 3; Python 3.11 clean 1 of 3 (one page-load timeout in each failing run).

## 2. Root-cause investigation

### 2.1 Failure A: `test_browser_overlay::test_repeated_toggling_adds_no_requests_timers_or_listeners` (CONFIRMED)

**Instrumentation:**
- `livePollingState().timers` (`src/johanna/web/modules/polling.js`) counts pollers whose `timer` is non-null, plus the expiry interval.
- A poller's `tick()` sets `timer = null` before its request and re-arms only after the request completes.
- So a poller with a request in flight is not counted.

**Cause (confirmed from the code):**
- The test read its baseline at an arbitrary moment. If a poller was mid-request (for example the quotes poller), the baseline was one lower: 4.
- The poller later re-armed, and the final read gave 5, although the toggling added no timer.
- The same race can occur in reverse at the final read. The observed failure was 5 against 4, and it reproduced at 1 in 10 in isolation.

### 2.2 Failure B: `test_browser_analysis::test_api_error_is_shown_and_other_pollers_continue` (NOT CONFIRMED)

**What the failure tells us:**
- The panel showed `backend_unreachable`. In `api.js` that is produced only when `fetch` throws and the cause is neither a timeout nor an abort, i.e. the connection itself failed.
- No server-side exception was captured. The server never handled the request.
- The test waits for the **first** error state, so a single failed connection on the first analysis request is enough to fail it.

**Hypotheses examined:**

| Hypothesis | Finding |
|---|---|
| Harness readiness race (old document read during navigation; `Browser.open` waits for `readyState === 'complete'`, which the old document satisfies) | **Ruled out for this test.** The preceding test calls `stopLivePolling()`, so the old document has no live analysis poller that could render `backend_unreachable`. The old document's state is "outdated", not "error" |
| Server lifecycle, port reuse or shutdown timing | No evidence. Each test uses a fresh port (`("127.0.0.1", 0)`). The server is listening before navigation, and the previous server is a different origin |
| Listen-backlog refusal (§2.3) | Mechanism confirmed, and consistent with the symptom. Occurrence in this failure **not directly observed** |

**Change:** none. With no confirmed cause, no test change was justified.

**Results:** 40 of 40 repeated runs passed, and it didn't fail in any full-suite run of this phase.

### 2.3 Page never renders: connection refusal (MECHANISM CONFIRMED; CAUSE SUSPECTED)

**Experiment 1 (scratchpad only):** the real `ExclusiveWSGIServer` class (`src/johanna/__main__.py`, the class the production backend uses), listening with its accept loop not yet running.

| Simultaneous connection attempts | Connected | Refused |
|---|---|---|
| 4 | 4 | 0 |
| 6 | 5 | **1** |
| 8 | 5 | 3 |
| 12 | 5 | 7 |
| 27 | 5 | 22 |

What this establishes:
- `request_queue_size` is 5 (the Python `socketserver` default).
- On Windows, attempts beyond the backlog are **refused**, after about 2 seconds of SYN retries. Linux would silently drop the SYN and retry instead.
- A browser opens up to 6 connections per host at once, during the B7.2 module load (25 modules plus `app.js`) and during polling bursts.
- So if the accept loop stalls for about 2 seconds under load, one connection fails:
  - a failed **module** request leaves the page dead (the heading never renders, a 10 s timeout);
  - a failed **API** request shows `backend_unreachable`.

**Experiment 2 (scratchpad only):** Failure B's test run 15 times with the test server's backlog patched to 1.
- 10 failed, all with the page-never-renders symptom.
- This shows a backlog overflow at page start produces exactly this failure.
- With the default backlog of 5, all 15 passed in isolation.

**What stays unconfirmed:** a refused connection was not captured during one of the actual failures. The attribution is a strong, evidence-based suspicion, not a proven cause.

**Production relevance:** the live backend uses the same class and backlog, so a busy machine could make the real dashboard fail to load or report `backend_unreachable`.

**Recommended (not implemented; needs approval):** set `request_queue_size` on `ExclusiveWSGIServer` to a larger value, for example 64. It's a one-line change in `src/`, followed by a re-run of this validation.

## 3. Test-only files changed

| File | Change | Reason |
|---|---|---|
| `tests/test_browser_overlay.py` | Added `_IDLE_TIMERS` (JS) and `_idle_timer_count(page, timeout=10.0)`. The baseline and final timer counts are now read only when no poller is in flight; the idle check and the count happen in **one** JS evaluation, polled every 20 ms with a bounded 10 s timeout | Failure A |

No other repository file was modified in this phase. The scratchpad experiments are outside the repository.

## 4. Why the original assertions are preserved

- **All four assertions are unchanged:**
  - document listener counts are equal;
  - the window `resize` listener count is equal;
  - the timer count is equal;
  - `len(stub.calls) == calls`.

  The canvas count assertion also remains.
- **Only the moment of measuring timers changed:** from "any time" to "a moment when no request is in flight". The count is still compared for exact equality.
- **The wait is condition-based**, not a sleep, and fails loudly if the pollers never go idle.
- **No retry was added at the test level.**
- **Detection still works.** In a scratchpad experiment (`test_leak_detection_probe.py`) the fixed logic was run with an injected leak midway through the toggle loop:

  | Case | Expected | Result |
  |---|---|---|
  | No leak | passes | **passed** |
  | Extra armed poller timer | the timer assertion fails | **detected** |
  | Extra document click listener | the listener assertion fails | **detected** |
  | Extra analysis request | the request assertion fails | **detected** |

## 5. Repeated-test results (20 consecutive executions each)

| Test | Python 3.11 | Python 3.13 |
|---|---|---|
| `test_repeated_toggling_adds_no_requests_timers_or_listeners` (fixed) | **20/20** (152 s) | **20/20** (155 s) |
| `test_api_error_is_shown_and_other_pollers_continue` (unchanged) | **20/20** (267 s) | **20/20** (257 s) |

Before the fix, the timer test reproduced at 1 in 10 on Python 3.13 in isolation.

**Browser regression group** (overlay, analysis, overlay phase 2, chart usability; 88 tests):

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| First run | 88 passed | 87 passed, 1 failed |
| Re-run of the 3.13 group | — | 2 failed |

All three failures were page-heading timeouts (§2.3), in tests other than the two being investigated:
- `test_status_label_is_drawn_last_opaque_and_inside_the_plot[R2-provisional]`;
- `test_inconsistent_payload_suppresses_phase2_only[…overlay window differs0]`.

## 6. Full-suite results

Every run: `pytest -q -W error::SyntaxWarning -p no:cacheprovider tests`. The single skip in every run is the existing `tests/test_journal_store.py:107` ("POSIX chmod", not applicable on Windows).

### 6.1 Final batch (all three runs per version)

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 2,398 passed, **1 failed**, 1 skipped, 541.91 s: `test_browser_chart_usability::test_storage_failure_does_not_break_the_chart` (page-heading timeout) | **2,399 passed**, 1 skipped, 534.00 s |
| 2 | **2,399 passed**, 1 skipped, 534.02 s | **2,399 passed**, 1 skipped, 534.75 s |
| 3 | 2,398 passed, **1 failed**, 1 skipped, 550.04 s: `test_browser_overlay::test_provisional_is_labelled_and_restricted` (page-heading timeout) | **2,399 passed**, 1 skipped, 535.25 s |

### 6.2 Earlier batch (stopped after run 1, at the user's request to restart)

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | **2,399 passed**, 1 skipped, 835.08 s | 2,396 passed, **3 failed**, 1 skipped, 950.11 s: `test_browser_analysis::test_r4_no_trade_shows_rule_and_the_t6_reason`, `test_browser_overlay::test_overlay_is_off_by_default_and_charts_page_only`, `test_browser_risk::test_no_action_controls_and_no_execution_wording` (all page-heading timeouts) |

**Across both batches:**
- Every failure (6 test executions) was the same page-never-renders timeout, in a different browser test each time.
- None was Failure A or Failure B.
- None involved the structural-target, TC6, Phase 4, risk, journal or shadow tests.

## 7. Ruff, formatting and Node syntax

- `ruff check src tests scripts`: **All checks passed**.
- `ruff format --check src tests scripts`: **166 files already formatted**.
- `node --check` on `src/johanna/web/app.js` and all 25 modules in `src/johanna/web/modules/`: **no syntax errors**.

## 8. P6.2b.8 implementation unchanged

- No file under `src/` was modified in this phase. Checked without Git: no `src/` file is newer than the P628 implementation report, which was last edited after the final P6.2b.8 source change. The only repository file newer than it is `tests/test_browser_overlay.py`.
- The integrity tests passed in every full-suite run on both versions:
  - `validate_structural_target` is the shared contract (`tests/test_structural_target_contract.py`);
  - TC6 fails all three no-target branches (`test_t6_setups.py`, `test_t6_decision.py`, and the contract tests);
  - Phase 4 revalidates independently, and malformed evidence gives a structured REJECTED with no exception (`tests/test_p628_phase4_targets.py`, including the API 200-not-500 test);
  - gross and net 1:2 checks and missing-cost UNVERIFIED are unchanged.
- `RiskPolicy`, `COST_TERMS` and `DecisionParameters` were not touched.

## 9. No production data or operational change

- **Not accessed:** `data/`, the production journal, keys, backups, WAL/SHM, MT5 or broker, production APIs and live market data.
- **Backend:** not started, stopped or restarted. The running production backend process was observed (process list only) and left untouched.
- **Not done:** no migrations, no service activation, no Git.
- **Scratchpad experiments** used loopback sockets, synthetic data and temporary test servers only. Leftover test-browser and load-generator processes from an over-loaded first experiment were cleaned up. That experiment is excluded from the evidence, because the browser couldn't even start under 8 busy processes.

## 10. Remaining limitations and unresolved failures

1. **Intermittent page-load timeouts** (6 executions across 8 full runs and the regression group, on both Python versions). The mechanism (Windows backlog refusal) is confirmed, and the attribution is strongly suspected. **Unresolved:** the fix is a production change (`request_queue_size`), which needs your approval and is outside this task. A test-only workaround would hide a weakness the live dashboard shares, so it wasn't applied.
2. **Failure B's exact trigger** was not observed. It is most likely the same refusal family.
3. **Acceptance criteria not fully met:** three consecutive clean runs were achieved on Python 3.13 but not on Python 3.11.
4. **Next step (proposal):** approve the backlog change, then re-run this validation, aiming for three clean runs on each version.
