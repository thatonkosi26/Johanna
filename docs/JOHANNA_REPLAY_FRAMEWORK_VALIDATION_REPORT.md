# Johanna — Replay Framework Validation Report (2026-11-20)

**Verdict:** the replay framework is **IMPLEMENTED and TESTED on synthetic data** (43 tests, both Python versions). It is **not validated on real data**, has never been run on real data, and validates **no strategy performance**.

> **Update (later on 2026-11-20, `REPLAY_VERSION` 2):**
> - "open at end" trades are now `unresolved` (censored) trades;
> - added tests: period boundaries (13, `JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md`) and out-of-sample registration (16, `JOHANNA_OOS_REGISTRATION_REPORT.md`);
> - the 43 tests below still pass, with one assertion renamed.

## 1. What was tested

All tests are in `tests/test_replay_framework.py` and use synthetic data only: the `t6_fixtures.trend_bars` paths and hand-built candles.

| Area | Tests | What is shown |
|---|---|---|
| Dataset validation | 15 | A valid report (count, gaps reported not filled, fingerprint, time basis). Each defect rejected without repair, input unchanged: duplicate, out of order, NaN, boolean price, h < l, l > body, naive time, non-UTC offset, misaligned time, missing key, negative volume, non-mapping row, unsupported timeframe, empty dataset. Insufficient history evaluates nothing |
| Determinism and leakage | 2 | The real T6 pipeline runs (R1–R7 vocabulary; R7 candidates appear on the synthetic trend; 661-candle window). Byte-identical JSON on repeat. **Prefix invariance:** decisions unchanged when later candles are removed **or altered** |
| Configuration | 5 | Period filter respected. Fingerprint stable for equal configurations and changed by period or cost changes. Invalid symbol, timeframe, strategy and holding refused |
| Phase 4 equivalence | 3 | Entry, stop, target and gross ratio **equal to the real Phase 4** (`RiskService.proposal`) for EURUSD BUY, EURUSD SELL and USDJPY BUY (3-digit tick rounding) |
| Rejection equivalence | 3 | `reward_risk`, `target_structure` and `target_direction` produced by both the replay and Phase 4 |
| Candidate ≠ approval | 2 | Only R7s are assessed. With unknown costs nothing is "approved"; with complete assumptions a net gate applies (pass, `net_reward_risk` rejection, `holding_unknown` when swap needs an unbounded window) |
| Simulation | 7 | Long target and stop. **Same-candle stop and target → flagged loss.** Gap through the stop → −2R at the open; gap through the target → exit at the target. Unfillable entry → opportunity, not a trade. Time exit; open at end. Short exits trigger on the ask (spread). `net_r` only with complete costs |
| Metrics | 3 | Win rate, average win and loss, expectancy, profit factor (None without losses), max drawdown, cumulative % at the policy risk. Gross-only labels when costs are unknown. End-to-end run with completed trades under complete assumptions, plus aggregation rows |
| Safety | 3 | The package imports nothing from live market, adapters, journal, API, application, shadow, persistence, market data or network modules, and has no file I/O or clock reads. The script **refuses `data/` paths** (lexically, before any filesystem access). The script runs on an explicit temporary synthetic file |

**Related diagnostics tests (Task C):** `tests/test_strategy_diagnostics.py`, 39 tests, including two added today:
- diagnostics output contains none of T6's banned trading words, and gross is never presented as net;
- **Phase 4 output is identical with or without the diagnostics in the envelope**.

## 2. Results

| Run | Python 3.11 | Python 3.13 |
|---|---|---|
| `tests/test_replay_framework.py` + `tests/test_strategy_diagnostics.py` | **82 passed** (23.2 s) | **82 passed** (23.3 s) |
| Ruff check / format | All checks passed; 179 files formatted | — |

**Full suites:** end-of-day runs on the final code (both versions; every run listed) are in `JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md` §9.4. Summary: no functional failure in 6 runs; Python 3.13 clean 3 of 3; Python 3.11 clean 1 of 3 (2 browser page-heading timeouts; individual re-runs passed, recorded separately).

## 3. Not validated (by design or pending approval)

- Any run on real historical data. **TC-I2 is blocked on archive-access approval.**
- Historical spreads per candle, execution delays and partial fills.
- Phase 4 account-level checks (sizing, margin, daily limit), which are not simulated.
- Strategies 2–4 (blocked on parameters).
- Statistical significance of any metric: no real sample exists.

## 4. Trading-safety confirmation

- **No change to:** T0–T6, TC1–TC6, `DecisionParameters`, the structural-target contract, `risk_engine.py`, `RiskPolicy`, `COST_TERMS`, cost calculations, SL/TP construction or execution logic. SHA-256 hashes of the P6.2b.8/risk files are unchanged.
- **Read-only reuse:** the replay imports `_target_check`, `_round_to_tick`, `RISK_POLICY` and `rollover_charges`; it never modifies them.
