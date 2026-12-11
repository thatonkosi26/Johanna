# Johanna — Deployment and Validation Report (2026-11-20 closeout)

**Scope:** validation of the current source tree (P6.2b.8 contract, B7.2, P6.2b.9 backlog, P6.2b.10 and closeout test corrections, non-gating diagnostics) and the deployment decision.

## 1. Summary

| Question | Answer |
|---|---|
| Required validation (3 consecutive clean full suites per Python version) | **NOT MET.** Across 18 full-suite runs today (12 parallel, 6 sequential), no version achieved 3 consecutive clean runs. Every failure was a browser page-load/connection timeout; all functional suites (contract, TC6, Phase 4, risk, costs, clock, journal, shadow, diagnostics) passed in every run |
| Failures seen | Only browser page-load/connection-family timeouts (Windows/Edge `ERR_NO_BUFFER_SPACE` family). No contract, TC6, Phase 4, risk, cost, clock, journal, shadow or diagnostics failure in any run |
| Backend restarted by me? | **No** (§6) |
| Running backend | PID 8436, started by the user 2026-11-20 08:21:03 UTC. It serves P6.2b.8 (decision v2), B7.2 and the P6.2b.9 backlog. It does **not** serve today's `strategy_diagnostics` |
| Deployed today by me | Nothing |
| Services | Shadow scheduler OFF (last set 2026-11-18 by the user, unchanged); monitoring, reconciliation and notifications inactive; autonomous execution inactive; broker execution disabled |
| Protected data / broker | Not accessed during the workday task (§8) |

## 2. Source changes under validation (no safeguard changed)

| File | Change | Decisions / Phase 4 / risk affected? |
|---|---|---|
| `src/johanna/__main__.py` (P6.2b.9) | `request_queue_size = 64` | No |
| `src/johanna/strategy_diagnostics.py` (new) | Non-gating trend-continuation diagnostics (TC-I1 feasibility estimate; trend maturity; pullback quality; confirmation timing; volatility; level context; TC1/TC2 overlap; higher timeframe reported unavailable). Pure; never raises; reads `RISK_POLICY.stop_buffer_atr` and `min_reward_risk` read-only; mirrors Phase 4's 1e-12 comparison tolerance | No / No / No |
| `src/johanna/market_analysis.py` | Attaches `strategy_diagnostics` to the analysis envelope next to the unchanged T6 `result` (like `overlay`); deep-copied for joined requests | No: the T6 result, journal capture (reads `result` only) and Phase 4 input are unchanged |

**Safeguard review:**
- Byte-identical (SHA-256) to before P6.2b.9: `analysis/targets.py`, `analysis/setups.py`, `analysis/decision.py`, `risk_engine.py`, `analysis/features.py`, `web/modules/polling.js`.
- No change to `RiskPolicy`, `COST_TERMS`, `DecisionParameters`, data paths, configuration, the service-control code, migrations or schema (v1–v6 registered; production v6).
- The changed source contains no scheduler, activation or order reference.

## 3. Independent review of P6.2b.8 (WP2)

- **`validate_structural_target`:**
  - fixed check order;
  - no coercion (booleans, strings, NaN and ±inf rejected);
  - missing, malformed, non-mapping, weak, wrong-side and non-finite input fails with a stable code, never an exception;
  - "entirely beyond" the reference for both directions;
  - clearance only when requested, and then it requires a positive ATR.
- **TC6:** calls the contract with the close and `clearance_atr` 1.0. Every no-target branch fails (decision v2).
- **Phase 4 (`_target_check`):**
  - calls the contract independently with the executable entry (ask for BUY, bid for SELL) and no clearance;
  - minimum strength is the default 2 or a *stricter* declared value, never lower. The envelope path `setup["result"]["parameters"]` was verified as live code, not dead;
  - `target_wrong_side` maps to `construction/target_direction`, everything else to `construction/target_structure`;
  - the structural stop and the gross and net 1:2 checks follow unchanged;
  - Phase 4 stays the final authority.
- **Tests always passing:** `test_structural_target_contract.py`, `test_p628_phase4_targets.py` (BUY/SELL, EURUSDc/GBPUSDc/USDJPYc × H1/H4/D1, JPY tick rounding, the API 200-not-500 case) and the risk suites pass in every run below.
- **The two named intermittents:**
  - `test_repeated_toggling…`: fixed in P6.2b.8 (idle-timer snapshot); never failed since;
  - `test_api_error_is_shown…`: no defect found; failed once in P6.2b.9 run 3 with the page-load symptom (connection family).
- **Conclusion:** no source defect found.

## 4. Test changes (test-only; no assertion weakened, nothing skipped)

| File | Change | Reason |
|---|---|---|
| `tests/risk_fixtures.py` | `PINNED_AT`, `pinned_fake`, `evidence_time`, `propose(at=)`; `stack()` passes its clock to the adapter | Deterministic risk tests (P6.2b.10) |
| `tests/test_risk_corrections.py` | `terms(when=)`, `_day(at)`, `run(at=, costs=None → evidence 1 h before at)`, `deal(at=)`; 1 rollover test + 7 deal-based daily-risk tests pinned | Rollover-hour and **midnight-boundary** instability |
| `tests/test_risk_safeguards.py` | `rich(at=)`, `sized(at=)`; 4 tests pinned | Rollover-hour instability |
| `tests/test_cost_evidence.py` | 2 tests pinned | Rollover-hour instability |
| `tests/test_risk_engine.py` | `deal(at=)`; 3 daily-limit tests pinned | Midnight-boundary instability |
| `tests/test_p6210_rollover_clock.py` (new, 17) | Boundary behaviour at pinned instants | Verify conservative rollover handling |
| `tests/test_strategy_diagnostics.py` (new, 37) | Feasibility against Phase 4 conventions, including a cross-check with Phase 4's own gross ratio when bid = ask = close; JPY scale; exact-boundary; all unavailable reasons; malformed input; module purity; non-gating proofs: T6 result identical, decision unchanged, a diagnostics failure never affects the analysis | WP3 |
| `tests/test_market_analysis.py` | Envelope key set and import guard each extended by one documented entry | WP3 |
| `tests/test_server_backlog.py` (P6.2b.9) | Backlog tests | P6.2b.9 |

**Clock verification:** a scratchpad time-shift harness ran the risk suites at simulated instants on both versions:
- 0 failures at 21:30, 21:59:50 and 22:00 UTC; summer 20:30; the gap week; year-end;
- 0 failures at 00:00:05, 00:00:30 and 00:00:59 UTC;
- 0 failures with the wall clock months before and after the pinned dates.

Before the fixes, the same harness reproduced exactly the 7 + 10 clock-dependent tests.

## 5. Full-suite results

Command: `pytest -q -W error::SyntaxWarning -p no:cacheprovider tests` (Python 3.11 `.venv311`, Python 3.13 `.venv`). The single skip in every run is the existing POSIX `chmod` skip (`tests/test_journal_store.py:107`).

### 5.1 P6.2b.10 code (before today's diagnostics), versions in parallel, 08:46–09:21 UTC

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 2,420 passed | 1 failed (page heading) |
| 2 | 2,420 passed | 2,420 passed |
| 3 | 2,420 passed | 2 failed (chart LIVE wait; page heading) |

### 5.2 Final code before the midnight-boundary fix, versions in parallel, 09:27–10:02 UTC

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 1 failed: `test_browser_overlay::test_untrusted_zones_are_muted_and_missing_location_gives_no_zones` (page heading), 2,456 passed | 1 failed: `test_browser_smoke::test_wheel_zooms_in_and_out_within_limits` (page heading), 2,456 passed |
| 2 | **2,457 passed** | 1 failed: `test_browser_smoke::test_late_answer_for_an_old_selection_cannot_overwrite_the_chart` (page heading), 2,456 passed |
| 3 | **2,457 passed** | **2,457 passed** |

### 5.3 Final code (including the midnight-boundary fix), versions run sequentially

2026-11-20, 10:06–11:01 UTC; one suite at a time.

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 2,456 passed, **1 failed** (549.53 s): `test_browser_overlay::test_pinned_zone_labels_stay_below_the_status_label` | 2,456 passed, **1 failed** (539.66 s): `test_browser_chart_usability::test_toggling_with_the_overlay_off_draws_nothing` |
| 2 | **2,457 passed** (540.45 s) | 2,456 passed, **1 failed** (541.65 s): `test_browser_smoke::test_dragging_pans_to_older_and_back_to_newer_candles` |
| 3 | 2,455 passed, **2 failed** (591.17 s): `test_browser_overlay::test_chart_interactions_work_with_the_overlay_enabled`, `test_browser_smoke::test_forming_candle_is_flagged_and_drawn_differently` | **2,457 passed** (533.60 s) |

- **Symptom:** all five failures were "Timed out waiting for `.page-heading h1`", the browser connection family. Each was a different browser test.
- **No other failure** in any run.
- **Finding for decision D1:** running the versions **sequentially did not remove the intermittents.** The rate was similar to the parallel runs, so concurrent suite load is not the cause.

**Every run is listed above; none is omitted.**

## 6. Deployment decision: no restart performed

- **Pre-checks done:**
  - running process identity (PID 8436, `python -m johanna`, Python 3.13 base interpreter, parent: the user's `cmd.exe`, working directory per the runbook and P6.2b.6a.1: the project directory);
  - source vs process start time (all P6.2b.8/B7.2/backlog source predates the 08:21 start);
  - schema compatibility (source registers v1–v6; production v6, so **no migration** on restart);
  - asset compatibility (no frontend file changed today).
- **Read-only health:** `/health` = ok; `/status`:
  - state running; manual mode;
  - `autonomous_execution_active: false`;
  - broker execution, signals, risk-management services disabled;
  - market monitoring "not_configured".
- **Why no restart:**
  1. The only undeployed change is the additive, non-gating `strategy_diagnostics`. It changes no safety or trading behaviour, so a restart is not *necessary*.
  2. The backend runs in your own console. Stopping it from this session would bypass the runbook's orderly Ctrl+C shutdown, and the new process would run outside your console, which changes the manual service-control model.
  3. The full-suite standard of 3 clean consecutive runs was not met, because of the environmental browser intermittents.
- **To deploy when you choose:** Ctrl+C in the backend window, then `python -m johanna` from `C:\Users\thato\Downloads\Johanna`. This triggers no migration, activates no service, and the scheduler stays OFF (its setting is persisted).

## 7. Quality checks

- `ruff check src tests scripts`: **All checks passed**.
- `ruff format --check src tests scripts`: **170 files already formatted**.
- `node --check` on `src/johanna/web/app.js` and 25 modules: **26 files, no errors** (no frontend file changed).

## 8. Data, broker and service confirmation

- **During the workday task:**
  - not accessed: `data/`, the journal, keys, backups, WAL/SHM, Parquet archives, MT5 and the broker;
  - no production migration, schema change or journal write;
  - production API use was limited to `GET /health` and `GET /status`.
- **Earlier on 2026-11-20, before the workday authorisation:** one user-approved, read-only two-query journal lookup for `docs/EURUSD_H4_PHASE4_ASSESSMENT_REVIEW.md`.
- **Not done:**
  - no scheduler, monitoring, reconciliation or notification activation;
  - no order or broker action;
  - no Git command;
  - no deletion of user files.

---

## 9. End-of-day addendum (2026-11-20, afternoon)

### 9.1 Acceptance matrix (Task A; verified against source and test files, not only reports)

| Item | Implemented (verified) | Tested | Passed | Unverified / criterion unmet | Deployed? | Restart needed? | Outstanding risk |
|---|---|---|---|---|---|---|---|
| P6.2b.8 structural-target contract | `analysis/targets.py`; TC6 `setups.clearance`; Phase 4 `_target_check` (hashes unchanged since P6.2b.9) | contract (78 cases), Phase 4 targets (82), TC6/decision, cross-stage property, risk suites | in every full-suite run today | 3-consecutive-clean full suites: **met on 3.13** (end of day), **unmet on 3.11** (browser intermittents only) | **Yes** (user restart 08:21 UTC) | No | Formal acceptance pending |
| P6.2b.9 backlog (`request_queue_size = 64`) | `src/johanna/__main__.py:31` | 4 backlog tests incl. a negative control | yes | full-suite criterion unmet (browser) | **Yes** | No | `ERR_NO_BUFFER_SPACE` is a different mechanism |
| P6.2b.10 + closeout deterministic clock tests | pinned helpers in `tests/risk_fixtures.py`, `test_risk_corrections.py`, `test_risk_engine.py`, `test_risk_safeguards.py`, `test_cost_evidence.py`; `test_p6210_rollover_clock.py` | harness sweeps at 18 instants × 2 versions; full suites | yes; 0 clock failures since | — | test-only | n/a | none known |
| `strategy_diagnostics` | `src/johanna/strategy_diagnostics.py`; `market_analysis.py` attaches it | 39 tests | yes | full-suite criterion unmet (browser) | **No** | **Yes** | none to trading (non-gating, proven) |
| B7.2 frontend shell | `web/app.js` + 25 modules (`node --check` clean) | browser suites | yes, except browser intermittents | report placeholders unfilled | **Yes** | No | browser intermittents (environment) |
| Replay framework | `src/johanna/replay/`, `scripts/run_replay.py` | 43 tests | yes (both versions) | never run on real data (approval needed) | n/a (offline; not served) | No | — |

**No item is declared fully validated while its full-suite criterion is unmet.**

### 9.2 Recommended browser validation policy (decision D1; for your approval)

The evidence:
- the failures are `net::ERR_NO_BUFFER_SPACE` inside Edge's network service, and the request never reaches the server;
- they occur under parallel **and** sequential runs, in varying tests;
- no application defect was found.

Parallel load is **not** established as the cause.

**Proposed policy (keeps the criteria strict):**
1. **Functional criterion unchanged:** every non-browser test must pass in every full-suite run. Any non-browser failure is a failure, with no rerun exemption.
2. **Browser failures are classified, never ignored.** A browser-test failure counts as *environmental* only if all of these hold:
   - the symptom is a page-load or connection timeout;
   - the instrumented capture (CDP `Network.loadingFailed` with a network-layer error such as `ERR_NO_BUFFER_SPACE` or `ERR_CONNECTION_REFUSED`) shows the request never reached the test server;
   - the same test passes when re-run individually.

   Anything else is an application failure.
3. **Every environmental failure is recorded:** test ID, run, error, capture evidence, and the individual re-run result. The original failing run stays in the report. **A passing re-run never replaces it.**
4. **Browser acceptance:** each browser test must pass at least once in each run's individual re-run set, and the environmental rate is reported per run. A rising rate, or a failure without network-layer evidence, blocks acceptance.
5. **Parallel investigation track:** try a different Chromium build (`JOHANNA_BROWSER`) and Edge network-service options in a dedicated, approved investigation. The policy is reviewed if the cause is found.

Until you approve a policy, the strict "3 consecutive clean runs" criterion stands and is reported as unmet.

### 9.3 Controlled backend restart checklist (to deploy `strategy_diagnostics`; NOT performed)

**Before:**
1. Confirm validation status (§5 and §9.4) and your acceptance.
2. Confirm no migration: `journal_store.MIGRATIONS` registers v1–v6; production is v6.
3. Confirm assets: no frontend file changed since the 08:21 UTC start.
4. Note the current process (PID, start time) and the scheduler state (OFF).

**Restart:**
5. In the backend `cmd.exe` window press Ctrl+C (orderly shutdown; MT5 workers stop).
6. From `C:\Users\thato\Downloads\Johanna` run `python -m johanna`. Do not pass a different config, and do not change `JOHANNA_DATA_DIR`.

**After:**
7. `GET /health` is ok.
8. `GET /status` shows: manual mode; autonomous execution false; broker execution disabled.
9. Scheduler still OFF on the Control Centre page.
10. One dashboard analysis view shows `strategy_diagnostics` in the `/api/market/analysis` response. Note that this request is an ordinary analysis capture, as normal dashboard use.

**Never** create proposals, intents or trades as a deployment test. **If startup reports any migration or refusal:** do not restart again; report it (runbook).

### 9.4 End-of-day full suites (final code incl. replay framework; versions in parallel)

2026-11-20, 11:23–12:00 UTC; `pytest -q -W error::SyntaxWarning -p no:cacheprovider tests`; 2,502 tests per run; the single skip in every run is the existing POSIX `chmod` skip.

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| 1 | 2,501 passed, **1 failed** (670.55 s): `test_browser_overlay_phase2::test_provisional_shows_muted_lines_without_swings`, page-heading timeout | **2,502 passed** (646.30 s) |
| 2 | **2,502 passed** (776.29 s) | **2,502 passed** (765.11 s) |
| 3 | 2,501 passed, **1 failed** (784.14 s): `test_browser_analysis::test_outdated_after_the_65_second_display_expiry`, page-heading timeout | **2,502 passed** (769.13 s) |

**Functional failures:** none. Every non-browser test passed in all 6 runs.

**Browser failures:** 2, both on Python 3.11, both page-heading timeouts. Individual re-runs, which **do not replace the original failures**:

| Test | Individual re-runs |
|---|---|
| `test_provisional_shows_muted_lines_without_swings` | 3 of 3 passed |
| `test_outdated_after_the_65_second_display_expiry` | 3 of 3 passed |

These runs carried no network capture. Under the proposed policy (§9.2) they are therefore *probable* environmental failures (matching symptom), **not confirmed**.

**Criterion:**
- **Python 3.13:** 3 consecutive clean runs, **met** for this code.
- **Python 3.11:** 1 of 3, **not met**.
