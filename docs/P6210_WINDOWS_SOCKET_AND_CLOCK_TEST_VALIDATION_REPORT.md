# P6.2b.10 — Windows Socket Investigation and Deterministic Risk-Test Validation

**Dates:** 2026-11-20 · **Scope:** investigation, test-only clock corrections, validation. **No source change was made in this phase.** The `request_queue_size = 64` change from P6.2b.9 was retained. Nothing was deployed in this phase.

## 1. Executive verdict

**PARTIAL**

| Problem | Result |
|---|---|
| Clock-dependent risk tests | **Resolved (test-only):** the seven tests are deterministic and verified across 13 simulated wall-clock instants on both Python versions |
| `ERR_NO_BUFFER_SPACE` | **Not resolved; no application defect found.** It is a client-side condition in Edge's network service under full-suite load, the request never reaches the server, and none of the following explain it: resource accumulation, port exhaustion, a specific test, test order, or browser age. **No source change was justified** |
| Acceptance | **Not met.** Python 3.11 was clean 3 of 3; Python 3.13 was clean 1 of 3, with three browser connection-family timeouts |

## 2. Findings

### 2.1 Clock-dependent risk tests (CONFIRMED cause, fixed in tests)

| | |
|---|---|
| Tests | `test_cost_evidence::test_negative_swap_uses_the_live_rate_and_rollover_events`, `::test_usdjpy_swap_uses_the_price_dependent_point_value`; `test_risk_corrections::test_real_rollover_schedule_is_used_from_the_evaluation_time`; `test_risk_safeguards::test_commission_reduces_the_volume`, `::test_spread_is_counted_exactly_once`, `::test_volume_is_always_rounded_down`, `::test_remaining_daily_allowance_binds_when_lower` |
| Clock source | `datetime.now(UTC)` in the helpers (`risk_fixtures.envelope`, `test_risk_corrections.run/_day/deal`, `synthetic_terms`) and the services' default clocks; FakeMT5's `time.time` |
| Production behaviour (unchanged, correct) | H-2 swap window `[evaluated_at, max(entry_valid_until, evaluated_at) + max_hours]`, where `entry_valid_until` is the next H1 close (`risk_engine.py:1511`, `cost_evidence.holding_window`). Rollovers in the window are counted inclusively |
| Test assumption (wrong) | "No rollover before the proposal expires". The fixture comment claimed `INTRADAY_HOURS` meant no rollover "in practice", which predates H-2 |
| Failure window | Whenever the next candle close is at or after the daily rollover:<br>• Mon–Fri about 21:00–22:00 UTC in winter; 20:00–21:00 in summer;<br>• **two** hours in the US/UK daylight-saving gap weeks;<br>• no failure on Saturday or Sunday |
| Reproduction | A scratchpad time-shift harness (pytest plugin shifting `datetime.now` and `time.time`, not part of the repository). Before the fix, a sweep of 586 risk/cost/shadow/Phase 4 tests at 39 instants failed **exactly these seven**, at 21:30, 21:59:50 and Friday 21:30 UTC, summer 20:30, the gap week (4 tests at 20:30, 7 at 21:30) and 31 Dec 21:30 |

### 2.2 Deterministic approach (test-only; existing clock-injection facilities)

- **`tests/risk_fixtures.py`:**
  - `PINNED_AT` = Wednesday 2026-11-18 12:00:30 UTC (mid-session; no rollover before the next H1 close; 168 h after it holds exactly 7 charges);
  - `pinned_fake(at)` uses FakeMT5's existing `now=` parameter;
  - `evidence_time(at)` sets synthetic evidence to 1 h before `at`;
  - `propose(..., at=)` injects the services' existing `clock=` parameter;
  - `stack()` now also passes its clock to `MetaTrader5Adapter(clock=)`, the adapter's future-timestamp guard. That was the last uninjected wall-clock read.
- **`tests/test_risk_corrections.py`:** `terms(when=)`, `_day(at)`, `run(at=)` and `deal(at=)` are optional; `None` keeps the previous behaviour.
- **The seven tests** evaluate at `PINNED_AT`. **Every assertion is unchanged.**
- **No global monkey-patching:** nothing global is patched, so there's nothing to restore. Injection matches the existing convention in `test_p6_corrective.py::_pinned`.
- **New `tests/test_p6210_rollover_clock.py`** (17 tests) verifies the conservative boundary behaviour at pinned instants:
  - just before, at, and just after the rollover (22:00:00 is inclusive);
  - the Wednesday triple;
  - summer 21:00 UTC;
  - a full week counting both edge rollovers (8);
  - a rollover inside entry validity reducing volume (1.29 → 1.27) **and** being rejected on net reward:risk (1.982 < 2);
  - Friday, Saturday and Sunday through the production `holding_window` and `rollover_charges` functions. At those times the full engine already fails closed (`server_clock_mismatch`).
- **After the fix:**
  - 700 tests at 13 instants on **both** Python versions all pass, including a wall clock **before** the pinned dates (2026-07-01) and after them;
  - the only exception is 00:00:30 UTC (§2.3).

### 2.3 Further clock dependence found (outside the seven; fixed later the same day in the workday closeout)

> **Update (closeout, 2026-11-20 12:03 local):** these 10 tests were pinned the same way under the workday authorisation (`run(at=)` now derives default evidence from `at`; `deal(at=)` in `test_risk_engine.py`). The harness shows 0 failures at 00:00:05, 00:00:30 and 00:00:59 UTC on both versions. See `docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md` §4.

- **Window:** within the **first 60 s after 00:00 UTC** (the broker trading-day start).
- **Affected:** 10 tests (24 cases) in `test_risk_corrections.py` and `test_risk_engine.py` fail. Their `deal(... ago=60)` losses fall into the previous trading day.
- **Same mechanism.** The fix is the same `at=` pinning.
- **Recommended** as a follow-up, test-only.

### 2.4 Windows `ERR_NO_BUFFER_SPACE` (NOT RESOLVED; evidence)

| Question | Evidence | Result |
|---|---|---|
| Which process reports it? | CDP `Network.loadingFailed` in the test browser. The browser is **Microsoft Edge** (`msedge.exe`, chosen by `find_browser`) | Edge's network service (`WSAENOBUFS`) |
| Does the request reach the server? | Server request log (scratchpad plugin) | **No:** the server never saw the failed requests; it answered everything else in at most about 200 ms |
| Connection churn? | `netstat` sampler during browser runs | Loopback `TIME_WAIT` peaked at about 3,300–3,400 per browser-group run and 5,724 during full parallel runs. About 77% were server-closed (no client port held). The dynamic range has 16,384 ports, with only 60 excluded |
| Can churn alone cause it? | Python client churn probe against the real server class | **No:** 8,804 connections at 1,281/s up to 8,567 `TIME_WAIT`, with **zero** errors |
| Repeated navigation? | 300 consecutive dashboard loads in one Edge | **0** failures, 0 errors; no accumulation |
| Are resources released? | Sampler after runs; process list | Loopback sockets returned to the baseline and `TIME_WAIT` drained within about 120 s. **No test-Edge process remained**; the 13 browsers per run were all launched and closed |
| Specific test, order or browser age? | 8 occurrences across runs | Different tests at module positions 2, 3, 4, 21, 27, 30 and 50; browser age 2.7 s once. **No pattern** |
| Leftover temporary data? | `%TEMP%\johanna-browser-*` | 23 old profile folders (about 1.2 GB) from runs stopped mid-way on 12–19 Nov. **None from complete runs**, so normal teardown is correct. Not deleted (outside scope) |

**Conclusion:**
- It is an intermittent operating-system / Edge network-service condition under the heavy load of two parallel suites.
- Within this scope, it is not attributable to an application or test-harness defect.
- **No correction was implemented**: keep-alive or a networking redesign was not justified by the evidence and was excluded by the brief.
- The P6.2b.9 backlog fix stays: its separate refusal mechanism stayed at zero.

**Privacy note:** one exploratory probe briefly summed counts over all `msedge.exe` processes, which included the user's own browser. Those numbers were discarded, and all later sampling was restricted to the test browsers (`johanna-browser-` profiles).

## 3. Files changed (this phase)

| File | Change |
|---|---|
| `tests/risk_fixtures.py` | `PINNED_AT`, `pinned_fake`, `evidence_time`, `propose(at=)`; `stack()` injects its clock into the adapter. Corrected the `INTRADAY_HOURS` comment |
| `tests/test_risk_corrections.py` | Optional `at`/`when` on `terms`, `_day`, `run`, `deal`; one test pinned |
| `tests/test_risk_safeguards.py` | `rich(at=)`, `sized(at=)`; four tests pinned |
| `tests/test_cost_evidence.py` | Two tests pinned |
| `tests/test_p6210_rollover_clock.py` | New: 17 boundary tests |

**No change to:** `src/`, rollover calculations, H-2, risk thresholds, cost handling, `RiskPolicy`, `COST_TERMS`, `DecisionParameters`, the structural-target contract, TC6 or Phase 4.

## 4. Focused and repeated results

- **Seven pinned tests and the new boundary tests:** pass on both versions. Sweep: 13 instants × 2 versions, all 700 tests pass except the §2.3 midnight family at 00:00:30.
- **Instrumented browser-group runs:** 4 runs of 176 tests. 1 `ERR_NO_BUFFER_SPACE` failure in run 1 and 1 in run 3; runs 2 and 4 clean.
- **20× targeted browser repeats (both versions, on the P6.2b.9 code):** 20/20 clean each (P6.2b.9 report §6). Not repeated in this phase.

## 5. Full-suite results (`pytest -q -W error::SyntaxWarning -p no:cacheprovider tests`; versions in parallel; 2026-11-20 08:46–09:21 UTC)

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | **2,420 passed**, 1 skipped (687.87 s) | 2,419 passed, **1 failed**, 1 skipped (688.01 s): `test_browser_overlay_phase2::test_inconsistent_payload_suppresses_phase2_only[<lambda>-overlay coverage]`, page-heading timeout |
| 2 | **2,420 passed**, 1 skipped (660.90 s) | **2,420 passed**, 1 skipped (650.24 s) |
| 3 | **2,420 passed**, 1 skipped (717.25 s) | 2,418 passed, **2 failed**, 1 skipped (731.67 s): `test_browser_chart_usability::test_toggling_with_the_overlay_off_draws_nothing` (chart LIVE wait); `test_browser_smoke::test_go_live_returns_to_the_latest_candles_and_follows` (page-heading timeout) |

- **The skip** in every run is the existing POSIX `chmod` skip.
- **No clock-dependent failures.**
- **Peak `TIME_WAIT`:** 5,724.

## 6. Quality checks

- `ruff check src tests scripts`: All checks passed.
- `ruff format --check`: all files formatted.
- `node --check`: 26 files, no errors.

## 7. Trading behaviour unchanged

SHA-256 hashes of `analysis/targets.py`, `analysis/setups.py`, `analysis/decision.py`, `risk_engine.py`, `analysis/features.py` and `web/modules/polling.js` are identical to those taken before P6.2b.9. No `src/` file changed in this phase.

Risk policy and costs are unchanged:
- 0.5% per trade; 2% daily;
- 1:2 minimum;
- `COST_TERMS` empty, so unknown costs stay UNVERIFIED and are never zero.

## 8. Operational restrictions

- **Not accessed in this phase:** `data/`, the journal, keys, backups, WAL/SHM, MT5, the broker, live data and production APIs. (A separate, user-approved two-query journal read happened for the EURUSD H4 review; it is reported there.)
- **Not done:** no backend control in this phase, no migrations, no service activation, no Git, nothing deployed.

## 9. Remaining risks and next step

1. `ERR_NO_BUFFER_SPACE` intermittents on Windows/Edge under parallel full-suite load. They block "3 consecutive clean on 3.13".
   **Options (decision needed):**
   - run the two versions sequentially instead of in parallel, and measure;
   - test with a different Chromium build (`JOHANNA_BROWSER`);
   - accept as environmental with documented evidence.
2. The midnight-boundary test family (§2.3): a test-only follow-up.
3. 1.2 GB of stale test-browser profiles in `%TEMP%`: you may delete them.
