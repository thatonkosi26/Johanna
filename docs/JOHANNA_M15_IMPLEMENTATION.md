# Johanna: L-P3 finalisation and M15 implementation (2026-12-03)

**Status:** M15 is IMPLEMENTED in source and TESTED on synthetic data only. It is **not deployed, not activated and not empirically validated**. Execution remains **DISABLED**, the shadow scheduler is **OFF**, and nothing was committed.

**Reading guide.**
- §A: the L-P3 closure.
- §B: what M15 changes.
- §C: verification.
- §D: data readiness.
- §E: safety and the runtime state.
- §F: changed files, hashes, open decisions and risks.

All test data in this cycle is synthetic. None of it shows market coverage, strategy performance or that any parameter suits M15.

---

## A. L-P3

| Item | State |
|---|---|
| Independent review | `range_reversal@v3` conditions **A** (distinct linked v2/v3 journal rows), **B** (ATR validation fails closed) and **C** (strict integer versions 2/3) were **accepted on 2026-12-03**. This is recorded as the user reported it; the reviewer's identity is not recorded in the repository. |
| Risk register | `tests/feature_harness.py` → `KNOWN_RISKS["L-P3"]`: `status: "resolved"`, with a completed `review` record (`reviewed: true`, date 2026-12-03, A–C). |
| Gate | `scripts/feature_freeze_gate.py`, by its established procedure, unchanged: **`FEATURE FREEZE (harness criterion): PERMITTED`, exit 0**, on Python 3.13.3 and 3.11.8, with 237/237 harness cases (re-run after M15: §C.5). |
| Feature freeze | **Not declared.** The gate is a precondition only. The freeze is the Phase 2 Day 8 task (Phase 2 acceptance, frozen feature contract v1). The L-P1 decision remains open (mitigated, non-blocking). |
| Technical acceptance vs. deployment | Technical acceptance (the review) is complete. Deployment was not performed by Claude. See §E for the backend the user restarted. |
| v2 preservation | The frozen v2 oracle `tests/fixtures/strategy_range_v2_reviewed_2026-12-01.py.txt` still hashes to `25298957cdb3db0d4050fa5aac091451f5e942d302e3fd68e6dea1cfcc220815`. v2 is reproducible with `strategy_range.evaluate(..., version=2)`, and on an M15 context too (`tests/test_m15.py`). `strategy_range.py` is unchanged by M15 (`f0d38d1a…3317`). |
| Demonstration sign-in | Knowingly retained by the user (2026-12-03) for the development/demo phase; proper authentication is deferred. This is an acknowledged limitation. Credentials are not reproduced in any document or package. The sign-in flow is unchanged. |

**Artifacts updated:**
- design doc §18.15;
- outstanding work register row 31;
- `JOHANNA_CURRENT_STATUS.md`;
- `ui-redesign-and-trading-configuration.md` §9;
- the roadmap tracker artifact (state v18 for L-P3; v19 records M15 and the runtime correction).

**Correction recorded in this cycle.** The L-P3 records written this morning said the backend from 2026-12-02 still ran v2. That was no longer true; see §E.1. The three documents now carry a dated correction.

---

## B. M15 implementation

### B.1 Approach (and why no strategy version changed)

M15 is integrated by **admitting M15 to the existing pipeline**: T1–T6, the shared `StrategyContext`, the four strategies and the coordinator. H4 is reported **beside** each M15 analysis as context.

**Nothing was added to the strategies:**
- no new rule, threshold, veto, entry convention or SL/TP formula;
- the strategies' parameters are candle counts and ATR multiples, so their rules run unchanged on M15 candles;
- the timeframe is part of the context, the context id and the decision records.

Each strategy keeps its version: TC 2, BR 1, RR 3 (v2 reproducible), LS 1. A version records a change of decision rules, and no rule changed. If M15-specific parameters are approved later, they need new versions (decision D7).

**H4 is context only** (decision D1). How each strategy should use H4 has not been approved, so H4 is not passed into any strategy, the coordinator or Phase 4. The existing `mtf` hook of `evaluate_strategies` stays unused because no strategy declares an HTF requirement. The envelope says so explicitly (`role: "context"`, `used_by_decisions: false`), and the UI repeats it.

### B.2 Shared infrastructure (workstreams A and B)

| Component | Change |
|---|---|
| `analysis/engine.py` | `SUPPORTED_TIMEFRAMES = ("M15", "H1", "H4", "D1")`. This is the T5 gate. `market_analysis.ANALYSIS_TIMEFRAMES`, the API, `risk_service`, `trading_config` and `timeframes` derive from it. M5, M1 and M30 stay refused before any snapshot is read. |
| T1–T4 (live market, snapshot, continuity, window/recency) | **Unchanged.** They already handled M15: `continuity.TIMEFRAME_SECONDS["M15"] = 900`, the session calendar, gap and duplicate handling, and the T4 recency dimension. They are now exercised on M15 windows. |
| T5/T6 features | **Unchanged** meanings, units and candle counts. The pipeline requires `required_candles() = 661` closed candles, and the service requests 662 (one extra for a possibly forming candle). On M15, 661 candles is about 6.9 trading days, against about 27.5 on H1: every count-based lookback covers ¼ of the H1 time span (decision D2). |
| `market_analysis.py` | For an M15 request, the service reads the H4 snapshot after the base and peer reads, with the same count. It adds `htf_context` to the envelope (`None` for H1/H4/D1, which read no context). `HTF_CONTEXT = {"M15": "H4"}`. |
| `htf_context` construction | Uses the existing, previously inactive `analysis/timeframes.build_timeframe_view` (design rules A1–A12; rule M1, "unknown is never a default"). It is `available` only when **all** of these hold: <br>- the H4 window is T4-accepted and tick-observed; <br>- no H4 candle closing after the M15 decision close is used, and an H4 candle closing exactly at it is used (A9); <br>- the selected H4 candle is the newest the calendar expects by then (**lag 0**, else `htf_stale`); <br>- it is not a partial-session candle (`htf_partial_session`); <br>- the server clock is proven UTC. <br>Otherwise it is `unavailable`, with reason codes and no states. A failed H4 read gives `htf_no_snapshot` plus the error code, and never changes the M15 result. |

### B.3 The four strategies (workstreams C–F)

All four run on the M15 `StrategyContext` through `evaluate_strategies`, in `STRATEGY_IDS` order, with unchanged code. The existing causal mechanisms apply as they do on H1, H4 and D1:
- closed candles only;
- pivot confirmation times;
- event-time levels;
- v3 reaction-time boundaries and ATR.

The following is what `tests/test_m15.py` checks per strategy and through the suite:

| Strategy | M15 state | H4 | Verified on M15 (synthetic) |
|---|---|---|---|
| Trend Continuation (v2) | Runs unchanged on M15 T6 conditions | Context only (D1) | Suite prefix invariance at 4 decision times; determinism; NOT_EVALUABLE on missing, duplicated, misaligned or gapped windows |
| Breakout and Retest (v1) | Runs unchanged; event-time levels from the shared context | Context only | Same |
| Range Reversal (v3; v2 reproducible) | Runs unchanged with v3 event-time boundaries and reaction-time ATR; no decision-time fallback | Context only | Same, plus v2 and v3 coexisting on one M15 context; versions 1, 4, `3.0`, `True` and `"3"` refused |
| Liquidity Sweep and Reversal (v1) | Runs unchanged | Context only | Same |

The existing per-strategy causal suites remain in force, and they are timeframe-agnostic:
- `test_feature_prefix_invariance.py` and the feature harness;
- `test_range_reversal_event_time.py`;
- the breakout/sweep event-time tests.

### B.4 Coordinator (workstream G)

**Unchanged** (`strategy_coordination.py`, hash in §F). On M15 it receives four independent records and produces one of its six final states:
- `NOT_EVALUABLE`;
- `NO_CANDIDATE`;
- `CONFLICT_NO_PREFERENCE`;
- `CANDIDATES_TIED`;
- `BELOW_ESTIMATED_MINIMUM`;
- `CANDIDATE_FOR_PHASE4_REVIEW`.

There is no voting and no priority. A defective M15 window makes all four strategies `not_evaluable` and the coordination `NOT_EVALUABLE`. That is distinct from a rejection, and never qualified. `NO_TRADE` remains the T6 outcome for refused windows.

### B.5 Risk compatibility (workstream H)

| Aspect | M15 behaviour |
|---|---|
| Entry validity / signal expiry | The existing one-candle convention: `_TIMEFRAME_SECONDS["M15"] = 900`, so a proposal is valid until the next M15 close (`as_of + 15 min`). This is the existing rule applied, not a new one (D5). |
| Swap window | Follows from entry validity plus the holding assumption, as before. |
| Holding period | **No M15 assumption exists, and none was invented** (D4). With production cost terms the net reward:risk is unverified, so an M15 proposal **cannot be approved**: it is `UNVERIFIED`, exactly as H1 is today. |
| Minimum reward:risk, SL/TP, sizing, daily risk, broker and margin checks | **Unchanged** `RiskPolicy`, enforced independently: minimum 1:2, SL = structure ± 0.25 ATR, TP = level. |
| Fail closed (new check) | `data/analysis_timeframe`: a proposal for a timeframe without a candle length (for example M5, M1 or M30) is **REJECTED**, because no expiry or swap window exists. Before this check, the engine could approve such a call when reached directly (the API refuses those timeframes earlier). This only tightens the rules. |
| Execution | **DISABLED**, unchanged (`autonomy.py` hash unchanged). |

**Observation, not changed.** The engine does not compare the envelope's own timeframe with the requested one. The real service always passes the same timeframe to the analysis, so this is not reachable through the API. Adding the check would be a new rule, so it is recorded here instead (risk R3).

### B.6 Out of scope (unchanged, still H1/H4/D1)

- shadow evaluation (`shadow_evaluation.TIMEFRAMES`);
- notifications;
- cost-evidence holding assumptions;
- replay;
- history exports.

**M5 and M1 remain unsupported**, both in the backend and in the UI.

### B.7 Frontend (Part 6)

These are the only frontend changes. The design and the demonstration sign-in are untouched.
- `state.js`: `ANALYSIS_TIMEFRAMES` now includes M15, so M15 is requested and analysed like H1, H4 and D1.
- `analysis.js`: when `htf_context` is present, a **"H4 context"** section reads: "Context only: H4 is shown beside this M15 analysis and is not used by the decision, the strategies or risk proposals". When H4 is unavailable it says so, lists the reasons and adds "No direction is assumed".
- `overlay.js`, `configuration.js`, `app.js`: texts now list M15. The configuration note says that M5 and M1 are never analysed, and that saved setup and confirmation preferences are recorded, not applied. The saved setup timeframe M15 now shows "Saved — not active"; it showed "unsupported" before.
- No M15 opportunity or performance is fabricated. The UI shows only what the backend returns.

---

## C. Verification

### C.1 Commands

```
<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider tests --junitxml=<log>.junit.xml   # .venv (3.13.3), .venv311 (3.11.8)
<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_m15.py
<venv>/Scripts/python.exe -m ruff check src tests scripts
<venv>/Scripts/python.exe -m ruff format --check src tests scripts
node --check src/johanna/web/app.js src/johanna/web/modules/*.js
<venv>/Scripts/python.exe scripts/feature_freeze_gate.py
```

### C.2 Focused results

| Suite | Result |
|---|---|
| `tests/test_m15.py` (new, 34 tests, synthetic) | 34 passed |
| Migrated analysis/risk/config suites (`test_market_analysis`, `test_htf_context`, `test_risk_api`, `test_shadow_peer_continuity`, `test_trading_config`) | 225 passed |
| Affected browser suites (`test_browser_analysis`, `_risk`, `_redesign`, `_smoke`, `_overlay*`) | 145 passed |

`tests/test_m15.py` covers:
- **Gating:** M15 accepted; M1 and M5 refused before any read.
- **T1–T6 on an M15 window:** accepted; `as_of` is the newest closed M15 candle.
- **M15 prefix invariance:** 12 future candles change nothing.
- **H4 alignment:**
  - available at a mid-H4 decision and at a shared close;
  - future H4 candles change nothing;
  - a missing newest H4 candle is refused, never replaced by an older one;
  - a lagging selection gives `htf_stale`;
  - a Sunday partial candle gives `htf_partial_session`;
  - a missing or non-UTC server clock fails closed;
  - a read failure gives `htf_no_snapshot`.
- **H4 never changes the decision, the suite or the coordination:** the envelopes are identical except for `htf_context`.
- **Suite and coordination:**
  - prefix invariance at 4 decision times, including near the weekly close;
  - determinism;
  - fail-closed `NOT_EVALUABLE` on missing history (R1), duplicates (R2), misaligned (R1) and gapped (R1) windows.
- **Range Reversal:** v2 and v3 coexist, and strict versions are enforced.
- **Risk:**
  - an M15 proposal expires at the next M15 close;
  - with production cost terms it is never approved;
  - M5, M1 and M30 are rejected `analysis_timeframe`.

### C.3 Full regression (stable tree: identical source hashes before and after both runs)

| Interpreter | Result | Time |
|---|---|---|
| Python 3.13.3 (`.venv`) | **4,124 passed, 0 failed, 1 skipped** (exit 0) | 18 min 30 s |
| Python 3.11.8 (`.venv311`) | **4,123 passed, 1 failed, 1 skipped** (exit 1) | 20 min 20 s |

- **Skipped:** the one skip on each interpreter is the known POSIX-only `chmod` test (platform-specific, not a failure).
- **The 3.11.8 failure:** `test_browser_overlay.py::test_overlay_is_off_by_default_and_charts_page_only`. It timed out after 10 s waiting for `#signin-form`, with one failed page request; no behaviour was asserted. The run shared the machine with an orphaned test process (§E.1). Re-run in isolation on 3.11.8, the test passed 3/3 and its file passed 30/30. The same test passed in the 3.13.3 run. The test is untouched by M15. It is reported as a load-related timeout, not hidden.

### C.4 Lint and JavaScript

- `ruff check`: all checks passed.
- `ruff format --check`: 260 files already formatted.
- `node --check`: every `web/app.js` and `web/modules/*.js` file passes.

### C.5 Gate (after M15)

`scripts/feature_freeze_gate.py`, unchanged procedure. On both 3.13.3 and 3.11.8: 237/237 harness cases passed, **`FEATURE FREEZE (harness criterion): PERMITTED`, exit 0**. The feature freeze itself is not declared (§A).

---

## D. Data readiness

| Item | State |
|---|---|
| Local evidence used | Synthetic, calendar-aware candles only: `tests/htf_fixtures.py`, whose prices are a deterministic function of the open time, so future candles never alter the past; `tests/risk_fixtures.py`, whose recorded envelopes were re-timed and re-labelled M15 for the risk tests. **All labelled synthetic.** |
| Real M15/H4 data | **None used.** No MT5 connection, no production data, no dataset registration and no replay. No verified M15/H4 historical dataset exists in the documented evidence. |
| Warm-up requirement | 661 closed M15 candles (about 6.9 trading days) for the base window, and 661 closed H4 candles (about 110 trading days) for the H4 view. Both are requested per analysis (662 each). |
| Evaluation coverage requirement | Not established. It needs many M15 decision points per symbol across sessions, weekly opens and closes, rollover and news periods. |
| Robust validation depth | Not established. It needs multi-month to multi-year M15 history per symbol, out-of-sample splits and cost evidence (including an M15 holding assumption), plus an approved replay of the four strategies at M15 cadence. |
| Timestamp semantics verified (synthetic) | UTC throughout; candles identified by open time; an H4 candle is usable at the M15 decision only when its close is at or before the decision close (A9); partial-session candles are refused; missing, duplicated, misaligned and gapped M15 windows are refused before T6. |
| Empirically unvalidated | Every strategy's behaviour, frequency and performance on M15; the meaning of the count-based parameters at M15 time spans (D2); the value of H4 context; the M15 cost and holding assumptions. |

**Next steps (separate authorisation needed for each):**
1. Acquire and verify M15 and H4 history per symbol (provenance, gaps, sessions).
2. Register the datasets.
3. Run an approved replay of all four strategies at M15 cadence.
4. Research M15 parameters (any adoption means new strategy versions).
5. Approve an M15 holding-period assumption.

---

## E. Safety

### E.1 Runtime state (read-only process listing, 2026-12-03 10:46 UTC)

- The 2026-12-02 backend (PID 28396) is **no longer running**.
- The running backend is `python.exe -m johanna`, **PID 35416** (two worker processes). It was **started 2026-12-03 08:22:19 UTC** from a `cmd.exe` window opened at 07:03:24 UTC.
- **Claude did not start, stop or restart it.** It is a user-controlled restart.
- `strategy_range.py` (v3) was last modified at 07:17:48 UTC, before that start. The running backend therefore **most likely runs Range Reversal v3**. This is inferred from file times, not verified inside the process. v2 and v3 decision records may both exist; the production journal was not inspected.
- The **M15 Python changes** (modified from 10:25 UTC) are **not loaded** by that process. They take effect only after a user-controlled restart, which is not authorised by this cycle.
- **Exception to note.** The backend reads the static frontend files from disk on every request (`api._static`). After a browser reload, it therefore serves the **M15 frontend** in front of a backend that still refuses M15. Selecting M15 in that UI would give a 400 `analysis_unsupported_timeframe`, shown as an error state. This has no trading effect: execution is disabled and no order path exists. Deploying the backend changes, or restoring the five frontend files from the evidence package's `before/` copies, would remove the mismatch. That choice is the user's.
- **Leftover test process.** One test run of Claude's own, stopped early in this cycle, left a `pytest` process (PIDs 19860/7288) writing only to a scratch log. Claude's request to stop it was not permitted, so it was left alone. It touches no production state. Its log is excluded from the evidence.

### E.2 Confirmations

| Requirement | Confirmed |
|---|---|
| Execution DISABLED | Yes. `autonomy.py` unchanged (hash in §F); no enabling state exists. |
| Shadow scheduler OFF | Yes. Not activated; shadow scope unchanged. |
| No backend restart or deployment by Claude | Yes (§E.1 records the user's restart). |
| No MT5 or broker activity | Yes. All tests use fakes or synthetic snapshots. |
| No orders placed, modified or closed | Yes. |
| No production journal, database or data access | Yes. `data/` was not read or written. |
| No dataset registration, no historical replay | Yes. |
| Execution permission policy unchanged | Yes. |
| Risk controls not weakened | Yes. One fail-closed check was added (§B.5). |
| No Git commands | Yes. |
| No credentials in documents or packages | Yes. The package builder redacts them. |

---

## F. Changed files

### F.1 This cycle (L-P3 closure + M15)

| File | Purpose |
|---|---|
| `src/johanna/analysis/engine.py` | M15 admitted to the T5 gate. |
| `src/johanna/market_analysis.py` | H4 read for M15; `htf_context` (context only, fail-closed alignment). |
| `src/johanna/risk_engine.py` | M15 candle length (one-candle expiry convention); new fail-closed `analysis_timeframe` check. |
| `src/johanna/web/modules/state.js` | M15 is an analysis timeframe in the UI. |
| `src/johanna/web/modules/analysis.js` | "H4 context" section (context only; unavailable reasons). |
| `src/johanna/web/modules/overlay.js`, `configuration.js`, `src/johanna/web/app.js` | Timeframe texts (M15 analysed; M5/M1 not). |
| `tests/test_m15.py` (new) | 34 synthetic M15 tests (§C.2). |
| `tests/test_market_analysis.py`, `test_htf_context.py`, `test_risk_api.py`, `test_shadow_peer_continuity.py`, `test_trading_config.py`, `test_browser_analysis.py`, `test_browser_risk.py`, `test_browser_redesign.py` | Assumptions "M15 is unsupported" migrated to M30 or to the new status. No test was weakened or skipped. |
| `tests/feature_harness.py`, `tests/test_feature_freeze_gate.py` | L-P3 resolved with a completed review; real-registry gate tests updated; the pending-review rule kept as a hypothetical test. |
| `docs/JOHANNA_M15_IMPLEMENTATION.md` (new), `phase2-multi-timeframe-interface-design.md`, `JOHANNA_OUTSTANDING_WORK_REGISTER.md`, `JOHANNA_CURRENT_STATUS.md`, `ui-redesign-and-trading-configuration.md` | L-P3 closure, runtime correction, M15 records. |

### F.2 Critical components unchanged by M15 (sha256)

| File | sha256 |
|---|---|
| `tests/fixtures/strategy_range_v2_reviewed_2026-12-01.py.txt` (v2 oracle) | `25298957cdb3db0d4050fa5aac091451f5e942d302e3fd68e6dea1cfcc220815` |
| `src/johanna/analysis/strategy_range.py` (v3; v2 reproducible) | `f0d38d1a46487172d3531933f1ff6454b94ea6dc0c274c1c45b4f5e1b6c33317` |
| `src/johanna/analysis/strategy_breakout.py` | `030785c102306dfa9dffd47c22e3522a059098793701546cd4e1a7bba09636d6` |
| `src/johanna/analysis/strategy_sweep.py` | `50bd7411006c19e6469798d31bdce79a90f297fa577ae7318f57f4a1318b0d90` |
| `src/johanna/analysis/strategies.py` | `da3f048c41fe269a431f991cda7f4b5ed1bbb3765ccc9d775b99df42728ae624` |
| `src/johanna/strategy_coordination.py` | `9b6d5dc8160312fc6872c5ca95f7c26bc6cf986f9638556b632c8373511d8aef` |
| `src/johanna/analysis/strategy_context.py` | `b346a912c1a684ed41bcdc7f0d0501635eb105fd430d07afad0d39c876c8c9c0` |
| `src/johanna/analysis/timeframes.py` | `e0047c8c3d82b6bb73ff32c0c93cf32d29bfd1c48d19efa5cbb5f01999c761a4` |
| `src/johanna/decision_journal.py` (fingerprint unchanged) | `76969fdcffbeda43d35bf36918fc6c7c70aa42a791f576f7f9f4a5cb163330d3` |
| `src/johanna/autonomy.py` (execution policy) | `522b4585c3f690313ab28210bd750010a92645f424def22a5fd2481681b2c27f` |
| `src/johanna/trading_config.py` | `1305dd9a9a2368ddedcfc47c2108c8871f0ef70d7a5c271421cb2b54124c22cf` |
| `src/johanna/shadow_evaluation.py` | `553d95a2eae7e47283405dc81c8333b3f8a37fb1deee3fc756d82e203b2b9d4c` |

### F.3 Open decisions (not invented, documented)

| # | Decision | Current handling |
|---|---|---|
| D1 | The role of H4 per strategy (gate, veto, filter or none) | Context only; no strategy reads it. |
| D2 | M15 parameter values (count-based lookbacks cover ¼ of the H1 time span) | Unchanged provisional parameters; research needed. Adoption means new versions. |
| D3 | H4 lag and partial-session policy | The design defaults: lag 0, partial refused. |
| D4 | M15 holding-period assumption (swap estimation) | None, so the net reward:risk is unverified and nothing is approved with production terms. |
| D5 | M15 entry validity | The existing one-candle convention (15 min). |
| D6 | Shadow, notifications, cost evidence, replay and history exports for M15 | Not extended (H1/H4/D1). |
| D7 | Strategy versioning for M15 | No bump (rules unchanged). Any M15-specific rule or parameter needs a new version. |
| D8 | M15/H4 historical data acquisition and validation | Not started (§D). |
| D9 | Entry refinement on M5/M1 | Deferred. |
| D10 | Deployment of v3 (probably live through the user's restart) and of M15 | The user's decision. |

### F.4 Outstanding risks

| # | Risk | Severity |
|---|---|---|
| R1 | The running backend serves the M15 frontend but not the M15 backend (§E.1). | Low (no trading effect) |
| R2 | The running backend probably serves v3 (inferred); v2 and v3 records may coexist (not inspected). | Informational |
| R3 | The risk engine does not check that the envelope's timeframe matches the requested one (not reachable through the service). | Low |
| R4 | No empirical validation of anything on M15. | Blocking for any trading use |
| R5 | The feature freeze is not declared (Day 8), and L-P1 is open. | Roadmap |
