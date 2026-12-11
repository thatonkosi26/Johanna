# Johanna — Replay Period Boundary Report (Fix A, 2026-11-20)

| Item | State |
|---|---|
| Strict period boundaries (defect F-1) | **Implemented and tested** (synthetic data only) |
| Replay on real data | **Not executed** (not authorised) |
| Strategy, TC1–TC6, Phase 4, costs | **Unchanged** (hashes in §5) |

## 1. Defect corrected

**Before:** `_in_period` limited *decisions* to `[start_utc, end_utc)`, but `simulate` followed an open trade to the end of the input. A development run given the full file could finish a trade with out-of-sample candles. An out-of-sample run could read candles after its end.

**Now:** a replay reads only the candles its period allows. A trade that is still open at the boundary is **unresolved (censored)**: never completed, never a win or a loss.

## 2. Implementation

| File | Change |
|---|---|
| `src/johanna/replay/periods.py` (new) | `plan_period(candles, timeframe, start, end, window)` returns the readable slice `[lo, hi]` |
| `src/johanna/replay/runner.py` | `run_replay` plans the period first, then works on `view = candles[lo:hi+1]` only: validation, decisions, assessments, simulation. Result gains a `period` block |
| `src/johanna/replay/simulation.py` | A trade open at the last readable candle has outcome `unresolved`, with `censor_reason`, `last_observed_t`, and `gross_r = net_r = None`. Previously `open_at_end` |
| `src/johanna/replay/metrics.py` | Adds `unresolved_trades`, `unresolved_by_reason`, `statistics_reportable` (≥ 30 completed trades) and `statistics_rule`. Unresolved trades never enter R statistics |
| `src/johanna/replay/config.py` | `REPLAY_VERSION` 1 → **2** (behaviour change). Adds `FROZEN_PROTOCOL` (dates, 30-trade rule, 5% flag). Period boundaries must be UTC `Z` times on a candle boundary, with start < end |

**The slice `plan_period` returns:**
- **End:** scanning stops at the first candle whose **close** is after `end_utc`. Only that candle's open time is read; no later candle is touched. Candles closing exactly at `end_utc` are readable, so a trade may run until the period's end, never past it.
- **Start (warm-up):**
  - the first decision is the first candle with a full 661-candle window and a close ≥ `start_utc`;
  - `lo` is exactly 660 candles before it;
  - earlier candles are scanned only for their open time and never validated, evaluated or simulated.
- **Censor reason:**
  - `period_end`: the input reaches the period's end, either extending beyond it or ending exactly at it;
  - `data_end`: the input stops earlier, or there is no period end.

**Decision timing is unchanged:** each decision sees only candles ≤ its own (prefix invariance), with the tick 0.5 s after the close and entry at the next open.

## 3. Tests (`tests/test_replay_boundaries.py`, 13 tests; synthetic data; no files)

The fixture `tests/replay_fixtures.py` places the synthetic path's genuine R7 long (decided at index 666, entered at 667) on chosen dates. "Sealed" candles raise on any read that is not permitted.

| Requirement | Test | What it shows |
|---|---|---|
| 1. Trade opened just before the development boundary | `test_trade_opened_just_before_the_development_boundary_is_censored` | Entry candle closes at exactly 2023-09-01T00:00Z. The trade is `unresolved`, `period_end`, with no R and no exit; last readable candle 2023-08-31T23:00Z |
| 2. Exit that would use the first out-of-sample candle | `test_first_out_of_sample_candle_cannot_complete_a_development_trade` | With a crafted gap through the stop on the 2023-09-01 candle, an unbounded simulation *would* complete the trade on that candle. The development replay's result is unchanged and the trade stays unresolved |
| 3. Trade open at the out-of-sample end | `test_trade_open_at_the_out_of_sample_end_is_unresolved` | Plan ends at the Friday 2026-10-30 close; the trade is `unresolved` / `period_end`. The registered end-to-end run is in `test_replay_registration` |
| 4. Warm-up available but not evaluated | `test_warmup_is_read_for_indicators_but_never_evaluated` | `first_decision − lo = 660`. Candles before the warm-up are sealed (time only) and the decisions are identical to the full run's |
| 5. No future candle accessed | `test_no_candle_after_the_boundary_is_accessed` | The first candle beyond the boundary: only `t` read. All later candles: zero reads |
| 6. Unresolved trades in metrics | `test_unresolved_trades_are_excluded_from_completed_statistics`, `test_dev_result_reports_the_unresolved_trade` | Excluded from wins, losses and R. Counted by reason. The 30-trade rule is marked "not statistical significance" |
| Decisions use only information to their time | `test_decisions_use_only_information_up_to_their_time` | Doubling every price after the boundary leaves the whole result identical |
| Data ending before the period end | `test_input_ending_before_the_period_end_is_censored_as_data_end` | `data_end` versus `period_end` |
| Boundary validation | `test_invalid_period_boundaries_are_refused` (3 cases) | Misaligned, non-`Z` and reversed boundaries are refused |
| Out-of-sample overlap | `test_exploratory_run_overlapping_out_of_sample_is_refused` | No period end, with decisions continuing into the frozen window: refused before evaluating (Fix B) |

**Existing tests:** `tests/test_replay_framework.py` (43) still passes. One assertion was updated: `open_at_end` is now `unresolved`.

## 4. Results

| Suite | Python 3.13 (`.venv`) | Python 3.11 (`.venv311`) |
|---|---|---|
| `test_replay_boundaries.py` | 13 passed | 13 passed |
| `test_replay_framework.py` | 43 passed | 43 passed |

Full-suite results: `JOHANNA_OOS_REGISTRATION_REPORT.md` §6.

## 5. Safety

- **Unchanged** (SHA-256 identical before and after; 23 files checked):
  - `analysis/*.py` (T0–T6, TC1–TC6, `targets.py`);
  - `risk_engine.py`, `cost_evidence.py`;
  - `market_analysis.py`, `strategy_diagnostics.py`;
  - `collectors.py`, `live_market.py`, `market_data.py`.
- No production data read or written. No replay on real data. No backend restart.

## 6. Limitations

- The run validates only the slice it reads. Defects in candles it never reads are not seen by that run; the export inspector checks the whole file beforehand.
- An unresolved trade is censored information. Many unresolved trades bias completed-trade statistics; the count is always reported next to them.
- `no_entry_candle` (a decision on the last readable candle) stays an opportunity record, now with `censor_reason`.

## Update 2026-11-21: explicit open and close times, and the exploratory boundary

**Open and close times (Q-1).** `t` is a candle's open. Its decision time is its close (open + 1 step). On the EURUSDc H1 c2 dataset:

| Candle | Open (UTC) | Close (UTC) | Role |
|---|---|---|---|
| Last development decision | 2023-08-31 22:00 | 2023-08-31 23:00 | development decision; out-of-sample warm-up |
| Shared boundary candle | 2023-08-31 23:00 | 2023-09-01 00:00 | development trade management only (closes exactly at the end; never a development decision); **first out-of-sample decision** |
| Last out-of-sample decision | 2026-10-30 20:00 | 2026-10-30 21:00 | out-of-sample decision (no entry candle follows) |
| Boundary marker | 2026-11-01 22:00 | 2026-11-01 23:00 | its open time is read for coverage; its prices are never read |

Development decisions close from 2019-01-02 01:00 through **2023-08-31 23:00**. 2023-09-01 00:00 is the exclusive end, not a decision close. The shared candle's prices form between 23:00 and 24:00 on 31 August, before the boundary instant. That makes it a shared *observation* (development trade management, first out-of-sample decision), not a shared decision.

**Exploratory exclusion of out-of-sample data (Q-4).** `run_replay` now refuses any run without a claimed out-of-sample registration whose readable slice contains a candle closing **after** 2023-09-01T00:00Z, whatever the role or period arguments. That covers out-of-sample candles used as decisions, as warm-up, for trade management, and the boundary marker's prices (`replay.identity.reads_protected_candles`, `replay.runner`). The check reads open times only and runs before any price is read; the tests use sealed candles that fail on any price access. A candle closing exactly at the start (formed before it) is not protected. A development registration cannot unlock out-of-sample reads, and data after the out-of-sample end are refused too while the guard applies (fail closed). Tests: `tests/test_replay_enforcement.py` (exploratory bypass section).
