# Johanna — Empirical Validation Readiness Audit (2026-12-03)

**Type:** offline audit (documentation only), prepared under the consolidated work-cycle brief of 2026-12-03.
**Basis:** existing source, tests and documentation, plus the research reports in `C:\Users\thato\JohannaResearch\history\reports`. No candle data was opened, and nothing was acquired, registered, converted or replayed.

**Governing documents:**
- `JOHANNA_EMPIRICAL_VALIDATION_PLAN.md` and `JOHANNA_EMPIRICAL_VALIDATION_REGISTER.md`. Both are **accepted as documents only (D-EV-1)**. D-EV-2 to D-EV-21 and every Tracker approval remain pending.
- Nothing in this audit authorises data collection, registration, replay, backtesting, an out-of-sample claim or implementation.

**Overall verdict: NOT READY.** No empirical-validation stage can start. Each stage is blocked by at least one of:
- missing data;
- missing engineering;
- an unmet regression gate;
- a pending decision.

The programme is **not** complete. Only its documentation is accepted.

## Categories

| Code | Category |
|---|---|
| **V** | Existing, verified capability (implemented, tested, and the tests pass in the current suite) |
| **P** | Proposed design (in the accepted plan; not implemented, not approved) |
| **U** | Implemented but unvalidated (exists in code; never used on real data, or not validated for this purpose) |
| **M** | Missing functionality |
| **D** | Pending user decision |
| **B** | Blocked work (cannot start until the listed items are resolved) |

## 1. Readiness matrix

| # | Area | Item | Cat. | Evidence / detail | Blocks |
|---|---|---|---|---|---|
| 1 | Datasets | EURUSDc H1 c2 dataset `EURUSDc_H1_baseline_v1_c2_d51acdd392a6` | **U** | Converted and validated. Verdict `ACCEPTED_WITH_EXPLICIT_EXCLUSIONS` (scope: Baseline v1 windows, about 2018-11-21 → 2026-11-01). Never registered or replayed. Source CSV sha256 `83f60789…4489`, server `Exness-MT5Real21` | S4 needs registration (Tracker D11) |
| 2 | Datasets | Void intermediate `…_c2_4753e357f1b5` | — | Must not be used. Disposal is readiness-report D13 (pending) | — |
| 3 | Datasets | EURUSDc M15, H4, D1; GBPUSDc and USDJPYc (all timeframes) | **M** | No file exists (`JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md`; research `converted/` holds EURUSDc H1 only) | S1 → everything |
| 4 | Data quality | EURUSDc H1 exclusions and flags | **V** (recorded) | 144 embedded daily-aggregate rows in the development windows (164 of 164 matching) and the other recorded exclusions (360 + 164 in the c2 addendum). 31 flagged session-boundary weeks (2018–2020), retained with flags. One unexplained one-hour gap (2025-09-03). Rows before the development warm-up not accepted | Confirmatory use needs the exclusions frozen (AC-DQ-3) |
| 5 | Data quality | Gap-caused R1 attribution (5% flag) | **M** | Not computed by the replay (OOS report §5; plan G-10) | AC-DQ-4 |
| 6 | Coverage | Required coverage EURUSDc, GBPUSDc, USDJPYc | **D** | H1/H4/D1: 2016-01-01 → 2026-11-01 (frozen protocol, formal acceptance pending: Tracker D12). M15: periods not set (D-EV-3). Scope D-EV-2 | S1 |
| 7 | M15 / H4 | M15 history depth on cent symbols | **M** (unknown) | U-1. Never checked | D-EV-3 |
| 8 | M15 / H4 | Warm-up: 661 M15 candles (≈ 6.9 trading days) plus a complete 661-candle H4 window (≈ 5 months) before the first M15 decision | **V** (requirement) / **P** (replay) | `required_candles()` = 661 (contract v1). Causal H4 alignment exists live (`analysis/timeframes.py`), not in replay | ENG |
| 9 | Conversion | History converter for H4, D1, M15 | **M** | `history_conversion.py` refuses any timeframe but H1 (`rules.timeframe != "H1"`). The inspector (`history_exports.STEPS`) knows H1/H4/D1, not M15 | S1 for every non-H1 dataset (engineering, needs approval) |
| 10 | Costs | Spread | **U** (LOW) | Bar `spread_points` carried in datasets; graded LOW; meaning unknown (U-3). Not used by simulation | D-EV-7, D-EV-19 |
| 11 | Costs | Commission, swap, slippage | **M** | No broker document, statement or fills (U-2, U-5). Collection is Tracker D15; integration Tracker D16 | Verified-net (D-EV-20) |
| 12 | Costs | Research cost module (`src/johanna/costs/`) | **U** | Implemented and tested on synthetic data; inert; no real evidence | — |
| 13 | Costs | Production `COST_TERMS` | **V** (empty) | Empty, so every Phase 4 proposal is `UNVERIFIED`. Unchanged | — |
| 14 | Spread accounting | Double-counting risk | **M** | Replay fills add one constant assumed spread (`ExperimentConfig.spread`); the cost calculator prices `entry_spread`/`exit_spread` from those fills (plan G-12) | AC-COST-6 |
| 15 | Spread accounting | SA-1 ask reconstruction; SA-2 spread at entry and exit; SA-3 single place of accounting; SA-4 double-count guard; SA-5 OHLC level fills; SA-6 observed versus assumed | **D** → **M** | Specification is D-EV-19 (pending). Implementation is part of ENG after that | S3 |
| 16 | Feasibility | Gross / scenario-net / verified-net | **V** / **U** / **M** | Gross: `gross_feasible_costs_unknown` (replay, synthetic-tested). Scenario-net: `net_feasible_under_assumptions` (synthetic-tested; needs a scenario id). Verified-net: no basis (D-EV-20; Tracker D15) | AC-COST-7 |
| 17 | Benchmarks | N1 / N2 | **P** (incomplete) | NB-1 to NB-7 open (D-EV-6). No benchmark may be reported | AC-STR-4 |
| 18 | Coordinator fingerprint | `strategy_coordination.py` in the implementation fingerprint | **M** | `replay_registry.IMPLEMENTATION_SOURCES` = `replay/*.py`, `analysis/*.py`, `risk_engine.py`, `cost_evidence.py`, `replay_registry.py` (plus `scripts/run_replay.py`). The coordinator is **not** covered. D-EV-17 pending; mandatory before any confirmatory registration | S5, S6 |
| 19 | Replay engine | Trend continuation, H1/H4/D1, one position per combination, censoring, gross/net metrics, prefix invariance, determinism | **V** (synthetic) | `tests/test_replay_*.py`. Never run on real data | — |
| 20 | Replay engine | Four-strategy suite and coordination in replay | **M** | `replay/runner.py` calls `evaluate_market_snapshot_with_validation` (T6 only) | S3 (D-EV-11) |
| 21 | Replay engine | Per-strategy Phase 4 construction offline | **M** | `replay/assessment.py` built for trend continuation's structure | S3 |
| 22 | Replay engine | M15 replay and H4 context | **M** | `REPLAY_TIMEFRAMES` = H1/H4/D1 | S3 |
| 23 | Replay engine | Per-strategy positions; episode grouping | **M** | — | S3 (after D-EV-5) |
| 24 | Episodes | Identity rules E-1 to E-7 | **D** | D-EV-5 pending | S3 |
| 25 | Out-of-sample | Pre-registration, canonical registry, one-time claim, exploratory guard, symbol identity | **V** (synthetic) | `tests/test_replay_registration.py`, `test_replay_enforcement.py`, `test_replay_boundaries.py`. Canonical registry directory does not exist (never created by code) | — |
| 26 | Out-of-sample | Claim timing (option (b) sequence) and combination accounting (AC-OOS-7) | **P** | D-EV-4 pending (recommended (b)) | S6 |
| 27 | Protocol | Frozen periods, warm-up, ≥ 30 reporting rule, 5% flag | **V** (in code) / **D** (document) | `replay.config.FROZEN_PROTOCOL`. Protocol document acceptance pending (Tracker D12). M15 periods (D-EV-3) | S2 |
| 28 | Feature contract | Contract v1 FROZEN | **V** | Day 8 report §8. All 19 contract module hashes verified unchanged in this cycle | — |
| 29 | Strategy versions | TC 2, BR 1, RR 3, LS 1; parameters provisional or experimental | **V** (versions) / **U** (parameters) | Phase 3 may still change versions. Confirmatory runs need settled versions (plan §9) | S3, S6 |
| 30 | Regression | AC-ENG-8 (complete, successful full runs on Python 3.11 and 3.13) | See `JOHANNA_PHASE3_IMPLEMENTATION.md` §6.5 | Phase 3 Day 1 run was not green (plan §1.6). The pre-Phase-3 baseline failed on 3.13 and was stopped on 3.11. Final Phase 3 runs and gate assessment: Phase 3 document §6 | S3 acceptance |
| 31 | Phase 3 | Phase 3 (Days 1–16) four-strategy engine | **V** (synthetic; `JOHANNA_PHASE3_IMPLEMENTATION.md`, `JOHANNA_PHASE3_DAY1_INDEPENDENT_REVIEW.md`) | Pending your acceptance; Days 9–10 BLOCKED on Tracker STRAT. Phase 3 changed `analysis/strategy_interface.py` and `analysis/strategy_breakout.py`, so the replay implementation fingerprint changes (nothing registered) | S3 (versions) |
| 32 | Calendar / news | Point-in-time historical calendar | **M** | Current-week client only, disabled (U-4; D-EV-13) | Stage G |
| 33 | ML | Dependency and pipeline | **M** | None (D-EV-12; D-EV-15) | Stage F |
| 34 | Demo | Observation source | **M** / **D** | Execution disabled; shadow covers trend continuation only (D-EV-14; Tracker SCHED) | Stage H |
| 35 | Parameter-table reconciliation | Research register BR/RR/LS table | **D** | D-EV-18 pending. A read-only proposal is in the evidence package; not applied | — |

## 2. Blocked work (dependency view)

| Step | State | Blocking items (matrix #) |
|---|---|---|
| S1 Data readiness | **Blocked** | 3, 6, 7, 9; D-EV-2, D-EV-3; Tracker DATA, Tracker D11 |
| S2 Protocol fixed | **Blocked** | 27; Tracker D12; D-EV-3, D-EV-4, D-EV-8, D-EV-10 |
| S3 Replay extension | **Blocked** | 14, 15, 18, 20–24, 30; D-EV-5, D-EV-11, D-EV-17, D-EV-19; Phase 3 versions settled |
| S4 Exploratory runs | **Blocked** | S1–S3; Tracker D11 (registration) |
| S5 Analysis plan frozen | **Blocked** | S4; D-EV-6, D-EV-7, D-EV-8, D-EV-9, D-EV-10, D-EV-16, D-EV-20; item 18 |
| S6 Confirmatory out-of-sample | **Blocked** | S5; S1 confirmatory-ready for every combination; S3 accepted; claim approval |
| S7–S9 (ML, news veto, demo) | **Blocked** | S6; items 32–34; D-EV-12 to D-EV-15; Tracker SCHED |

## 3. What can proceed without new approval

Only documentation and offline analysis that decides nothing (as this audit does). Every engineering item needs its own approval, for example:
- the converter extension (item 9);
- the replay extension (items 20–23);
- the fingerprint change (item 18).

## 4. Safety

- Execution DISABLED; shadow scheduler OFF.
- No MT5 or broker contact. No data acquired, opened, registered, converted or replayed. No out-of-sample claim.
- No production journal or database access. No Git.
