# Johanna — Strategy Acceptance Criteria

**Date:** 2026-11-19 · **Type:** documentation only
**Defines:** the measurable requirements an implementation of each strategy must meet before it may advance a lifecycle stage (`docs/JOHANNA_FOUR_STRATEGY_SPECIFICATION.md` §H).
**Single source of definitions:** strategy rules, reason codes and parameter ids are defined in the specification; open values and decisions are in `docs/JOHANNA_STRATEGY_RESEARCH_REGISTER.md`. This document only states what must be demonstrated. Where a criterion depends on a parameter that is `NOT YET DEFINED`, the criterion cannot be met until the register records an approved value.

Meeting these criteria shows that an implementation is correct and safe. **It does not show that a strategy is profitable.**

---

## 1. Criteria common to every strategy (C-*)

### 1.1 Synthetic and unit tests

| Id | Requirement | Measurable pass condition |
|---|---|---|
| C-1 | Valid BUY case | At least one deterministic synthetic history (or hand-written feature set) qualifies a bullish candidate with every check passing and a contract-valid `selected_level` |
| C-2 | Valid SELL case | Independent mirror case (not merely a code path flip) qualifies bearish |
| C-3 | Each rejection reason | Every proposed reason code of the strategy is produced by at least one dedicated test, alone (one failing condition at a time) |
| C-4 | Missing evidence | Each required input made unavailable → `not_evaluable` (R5-equivalent), never `qualified`, never an exception |
| C-5 | Malformed evidence | `None`, NaN, ±inf, wrong types, missing keys in strategy inputs → coded rejection or `not_evaluable`, no exception (pattern: `tests/test_structural_target_contract.py`) |
| C-6 | Data-quality failures | Rejected T4 window, provisional (`clock_only`/`forming`) last candle, stale snapshot, untrusted T5 → no qualification (R1/R2/R5 equivalents) |
| C-7 | Structural-target failures | No target, weak, wrong side, invalid evidence → strategy does not qualify; and Phase 4 independently rejects an envelope claiming success with invalid target evidence |
| C-8 | Determinism | Ten repeated evaluations of identical inputs give byte-identical JSON; inputs not mutated |
| C-9 | No look-ahead | Prefix invariance: results for a prefix are unchanged when later candles are appended or altered; only confirmed pivots and closed `tick_observed` candles affect a decision |
| C-10 | Signal-free analysis output | Strategy output contains none of the banned trading words (existing `BANNED` list) |
| C-11 | Candidate contract | Every evaluation emits all *required* fields of the common candidate contract (spec §C); rejected evaluations carry `invalidation_reason` |
| C-12 | Cross-stage property | Whatever the strategy qualifies passes `validate_structural_target` as Phase 4 applies it (property test over deterministic random inputs, both directions) |
| C-13 | Symbols and price scale | EURUSDc, GBPUSDc and USDJPYc (3-digit) cases, including tick rounding through Phase 4 |
| C-14 | Timeframes | H1, H4 and D1 cases |
| C-15 | Phase 4 unchanged | The full existing risk suite passes unmodified; no change to `RiskPolicy`, `COST_TERMS`, stop/target methodology or thresholds |
| C-16 | Existing strategies unchanged | Trend-continuation outputs for the existing fixtures are identical before and after the change (except where an approved change says otherwise) |
| C-17 | Duplicates and overlap | Two strategies qualifying the same symbol/timeframe/direction/candle/level are detected by the duplicate key (spec §E) and are not treated as independent exposure; opposing qualified candidates are both recorded and flagged |
| C-18 | Full suite | Three consecutive clean full-suite runs on Python 3.11 and on 3.13; ruff and format checks clean; no assertion weakened, no test skipped to pass |
| C-19 | Diagnostics are non-gating | Any diagnostic measurement a strategy emits (e.g. `strategy_diagnostics`) is computed after the decision, is never read by the strategy, the shared contract or Phase 4, and a test shows the decision and the strategy output are identical with the diagnostics present, absent or failing |

### 1.2 Historical evaluation (C-H*)

| Id | Requirement |
|---|---|
| C-H1 | Backtest uses the same strategy and Phase 4 code as live evaluation |
| C-H2 | Training and test periods fixed in advance and recorded; parameters chosen on training data only |
| C-H3 | Out-of-sample and walk-forward results reported separately from in-sample |
| C-H4 | Costs modelled from approved evidence or explicit conservative scenarios; a zero-cost run may appear only as a labelled reference, never as the result |
| C-H5 | All §G metrics reported per symbol, timeframe and market condition, with trade counts |
| C-H6 | Sample size: results below the minimum sample size (RQ-G-1, not yet defined) are labelled inconclusive |
| C-H7 | Reproducible from saved bar sets and recorded parameter values |

### 1.3 Forward-shadow evaluation (C-F*)

| Id | Requirement |
|---|---|
| C-F1 | Runs only after explicit scheduler-activation approval |
| C-F2 | Records every evaluation (qualified or not) with strategy id, version and reason codes |
| C-F3 | Compares forward frequencies and Phase 4 outcome distribution with the backtest; material divergence is reported, not tuned away |
| C-F4 | Minimum forward period and sample: NOT YET DEFINED (RQ-G-2) |
| C-F5 | No execution, no unattended operation; shadow intents remain research records |

---

## 2. Trend continuation (TC-A*)

Applies to any future change to Strategy 1; the P6.2b.8 implementation demonstrates TC-A1–TC-A6 in `tests/test_t6_setups.py`, `tests/test_t6_decision.py`, `tests/test_structural_target_contract.py` and `tests/test_p628_phase4_targets.py`. Current full-suite status (C-18) and the non-gating diagnostics tests (C-19, `tests/test_strategy_diagnostics.py`): `docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md`.

| Id | Requirement |
|---|---|
| TC-A1 | All six TC6 evidence cases produce their evidence ids in both directions; cases 1–3 fail (decision v2) |
| TC-A2 | TC1–TC5, V1 and V2 tests pass unmodified unless a change to them is explicitly approved |
| TC-A3 | Every R7 carries a contract-valid `selected_level` (real-pipeline and random property tests) |
| TC-A4 | Phase 4 rejects missing/weak/wrong-side/malformed levels independently of the checklist |
| TC-A5 | Gross and net 1:2 failures remain rejections; missing costs remain UNVERIFIED |
| TC-A6 | No threshold in `DecisionParameters` changes without a register decision backed by C-H evidence |
| TC-A7 | Baseline: v2 candidate frequency and Phase 4 pass rate measured (historical and, once approved, forward) before any improvement is evaluated |

## 3. Breakout and retest (BR-A*)

| Id | Requirement |
|---|---|
| BR-A1 | Valid BUY: established resistance → confirmed close above → retest within window and tolerance → acceptance → confirmation → contract-valid target (C-1) |
| BR-A2 | Valid SELL mirror (C-2) |
| BR-A3 | Each of `br_no_established_level`, `br_break_not_confirmed`, `br_false_breakout`, `br_no_retest_in_window`, `br_retest_failed`, `br_no_acceptance`, `br_confirmation_missing`, `br_no_structural_target`, `br_input_unavailable` produced alone |
| BR-A4 | A level first established *after* the break never qualifies (no look-ahead in "established") |
| BR-A5 | A break or retest on a non-`tick_observed` candle never qualifies |
| BR-A6 | A retest exactly at the window boundary and exactly at the tolerance boundary has a documented, tested inclusive/exclusive result |
| BR-A7 | The same event cannot qualify both breakout-retest and liquidity-sweep (exclusivity rule, RQ-LS-3) |
| BR-A8 | Parameters BR-P1…BR-P8 have approved values in the register before implementation starts |

## 4. Range reversal (RR-A*)

| Id | Requirement |
|---|---|
| RR-A1 | Valid BUY at support and SELL at resistance of a validated range |
| RR-A2 | Each of `rr_no_range`, `rr_boundary_not_validated`, `rr_range_too_narrow`, `rr_cost_not_viable`, `rr_not_at_boundary`, `rr_no_reversal_evidence`, `rr_confirmation_missing`, `rr_range_broken`, `rr_no_structural_target`, `rr_input_unavailable` produced alone |
| RR-A3 | A confirmed close beyond a boundary invalidates the range for reversal on that and later candles |
| RR-A4 | `rr_cost_not_viable` only rejects earlier; a range passing it is still subject to Phase 4's full net check (test: a range passing the pre-check but failing net 1:2 is REJECTED by Phase 4) |
| RR-A5 | Regime change to `trending` prevents qualification |
| RR-A6 | Parameters RR-P1…RR-P7 approved before implementation |

## 5. Liquidity sweep and reversal (LS-A*)

| Id | Requirement |
|---|---|
| LS-A1 | Valid BUY after a sweep of a meaningful low with close back above; valid SELL mirror |
| LS-A2 | Each of `ls_no_reference_extreme`, `ls_no_sweep`, `ls_penetration_insufficient`, `ls_no_reentry`, `ls_accepted_beyond_level`, `ls_confirmation_missing`, `ls_no_structural_target`, `ls_input_unavailable` produced alone |
| LS-A3 | Acceptance beyond the swept level (LS-P6) never qualifies as a sweep |
| LS-A4 | A wide sweep giving a distant structural stop is passed to Phase 4 unchanged and rejected there on reward:risk if applicable (no stop shortening) |
| LS-A5 | Exclusivity with breakout-retest (BR-A7) |
| LS-A6 | Parameters LS-P1…LS-P6 approved before implementation |

---

## 6. Stage gates

| Stage (spec §H) | Must be met |
|---|---|
| 2 → 3 (implementation → tests accepted) | C-1…C-18 and the strategy's *-A criteria |
| 3 → 4 (backtesting) | Register parameters approved; harness available |
| 4–5 (historical, OOS) | C-H1…C-H7 |
| 6 (forward-shadow) | Scheduler approval; C-F1…C-F5 |
| 7–8 (review, approval) | Written review of all evidence; explicit user approval recorded in the register |
