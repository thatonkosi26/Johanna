# Johanna — Historical Replay Framework

**Status (2026-11-20):** IMPLEMENTED (source) and TESTED on synthetic data. **Hardened later the same day (`REPLAY_VERSION` 2):** strict period boundaries (`JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md`) and out-of-sample pre-registration (`JOHANNA_OOS_REGISTRATION_REPORT.md`). **Not used on any real data.** Replaying the production bar archive (improvement-register TC-I2) needs separate, explicit approval. No historical strategy performance is validated by the existence of this framework.

**Code:**
- `src/johanna/replay/` (`dataset.py`, `config.py`, `periods.py`, `identity.py`, `runner.py`, `assessment.py`, `simulation.py`, `metrics.py`)
- `src/johanna/replay_registry.py` (registration files; outside the pure package)
- `scripts/run_replay.py`

**Tests:** `tests/test_replay_framework.py`, `tests/test_replay_boundaries.py`, `tests/test_replay_registration.py`. **Validation:** `docs/JOHANNA_REPLAY_FRAMEWORK_VALIDATION_REPORT.md`.

## 1. Purpose

Controlled, reproducible offline experiments for the existing trend-continuation strategy on EURUSD, GBPUSD and USDJPY × H1, H4 and D1. The structure is designed so that additional strategies can later be compared on identical data.

The framework does **not** add a second implementation of any trading rule:
- T2–T6 run unchanged;
- the risk stage reuses Phase 4's own target check and rounding.

## 2. Architecture

```
candles (explicit input, UTC bar-open times, bid prices)
   │  dataset.validate_candles  ── invalid → DatasetError (never repaired)
   ▼
for each candle i with a full 661-candle window (optional decision-period filter):
   runner.replay_snapshot(candles[i-660 .. i])      only candles ≤ i
   ▼
   analysis.decision.evaluate_market_snapshot_with_validation   (T2 freshness, T3/T4 window, T5, T6: UNCHANGED)
   ▼  evaluation record (rule, outcome, direction, failed checks)
   R7 only → assessment.assess   (candidate ≠ approved trade)
   ▼  rejected (with Phase 4 check id)  |  gross_feasible_costs_unknown  |  net_feasible_under_assumptions
   feasible → simulation.simulate from candle i+1
   ▼  unfilled / skipped_position_open (opportunities)  |  unresolved (censored)  |  completed simulated trade
metrics.summarise → structured result (JSON-safe) ; metrics.aggregate → comparable rows
```

| Stage | Meaning | Never |
|---|---|---|
| **Strategy candidate** | T6 rule R7 (`TRADE_CANDIDATE`, `actionable: false`) | treated as approved |
| **Risk assessment** | Phase 4 structural construction at the decision time | called "approved" without complete cost assumptions |
| **Hypothetical simulated trade** | A feasible assessment that could be filled at the next available price | filled at a price that was not available |
| **Completed simulated trade** | Exit reached inside the data | counted while still open |
| **Rejected / unfilled opportunity** | Recorded with its reason | dropped silently |

## 3. Data contract (`dataset.py`)

- **Format:** a list of `{"t", "o", "h", "l", "c", optional "v", "spread_points"}`.
  - `t` is the bar **open** time, ISO-8601 UTC ending in `Z`, aligned to the timeframe: H1 on the hour; H4 at 00, 04, …, 20 UTC; D1 at 00:00 UTC.
  - **Timezone:** the Exness server reports UTC. Data on another time base must be converted *before* replay; it is never shifted.
  - **Prices are bid prices** (the MT5 bar convention).
- **Rejected, never repaired:**
  - missing keys;
  - non-UTC or naive times;
  - misaligned times;
  - duplicates or out-of-order bars;
  - non-finite, non-positive or boolean prices;
  - inconsistent OHLC;
  - negative volume or spread.
- **Gaps are reported, not filled.** Whether a gap inside a window is acceptable is decided by the unchanged T3/T4 rules at each step. As in the live path no peer symbols are used, so an unexplained gap gives R1.
- **Insufficient history** (fewer than 661 candles): no evaluation; `insufficient_history: true`.
- **Dataset fingerprint:** SHA-256 of the exact values.

## 4. Decision-time snapshot (`runner.replay_snapshot`)

The snapshot is the one a live read just after candle `i` closed would give:
- **Tick:** 0.5 s after the close; bid = close of `i`; ask = bid + the assumed spread, or bid if the spread is unknown.
- **Window candles:** all labelled `tick_observed`. They closed before the decision time *by construction*, which is what live closure evidence establishes.
- **Isolation:** T2/T4 accept it exactly as a fresh live read. No candle after `i` is present.
- **Look-ahead tests:**
  - decisions for a prefix are identical when later candles are removed or altered (prefix invariance);
  - the same input and configuration give byte-identical JSON.
- **Strategy evaluation protocol (approved 2026-11-22):**
  - each evaluated candle is the decision candle of its own 661-candle window ending at it, never an early candle inside a longer window;
  - the strategies need T6's market-condition states for that candle, stamped with its own `as_of_utc`;
  - missing states, unconverged or invalid ATR (T6's per-candle rule) and unavailable market evidence fail closed (`not_evaluable`).
  - Full text: `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` §11. Documentation only: no replay has been run.

## 5. Risk assessment (`assessment.py`)

Phase 4's construction, offline and **reusing Phase 4 code**:
- **Target:** `risk_engine._target_check`, the shared structural-target contract with minimum strength never lowered, against the executable entry: ask for BUY, bid for SELL.
- **Stop:** beyond the last confirmed swing by `RISK_POLICY.stop_buffer_atr` × ATR14.
- **Target level:** the TC6 near edge.
- **Rounding:** `risk_engine._round_to_tick`.
- **Checks:** stop/target direction rules, and gross 1:2 with Phase 4's `1e-12` tolerance.

The equivalence tests show entry, stop, target and gross ratio **equal to the real Phase 4** for BUY and SELL on EURUSD and BUY on USDJPY (3-digit). The rejection IDs match for `reward_risk`, `target_structure` and `target_direction`.

**Not simulated:** sizing, margin, the daily risk limit, account freshness and broker volume limits. These need a live account. Results are in R, which is independent of position size.

**Costs:**

| Cost assumptions | Outcome | Net results |
|---|---|---|
| Any component unknown (the default) | `gross_feasible_costs_unknown` | None |
| All components given (experiment assumptions) | Price-unit net estimate gated at 1:2 → `net_feasible_under_assumptions` or rejected (`costs/net_reward_risk`) | Yes |

Swap needs a bounded holding window (`max_holding_candles`) and is counted with the production rollover schedule (`cost_evidence.rollover_charges`).

## 6. Simulation (`simulation.py`): OHLC limitations made explicit

| Situation | Rule |
|---|---|
| Entry | Open of candle `i+1`. BUY at ask (open + spread), SELL at bid |
| Fill already at or beyond the stop or target | `unfilled_price_beyond_levels` (an opportunity, not a trade) |
| Exit trigger | BUY on bid bars; SELL on ask = bid + spread |
| Stop and target both inside one candle | Stop first (loss), flagged `ambiguous_intrabar` |
| Gap through the stop | Exit at the open (worse than −1R) |
| Gap through the target | Exit at the target (no favourable gap) |
| `max_holding_candles` | Time exit at that candle's close |
| Period or data ends first | `unresolved` (censored: `period_end` or `data_end`), never a win or loss, excluded from completed metrics, counted and kept. Candles closing after `end_utc` are never read |
| New candidate while a position is open | `skipped_position_open` (unless `allow_overlap`) |

- **R units:** 1R = |fill − stop|.
- **`gross_r`:** spread-inclusive, excluding commission, slippage and swap (Phase 4's gross convention). With an unknown spread it is computed at zero spread and labelled cost-incomplete.
- **`net_r`:** only with complete cost assumptions.

## 7. Metrics (`metrics.py`)

**Counts:**
- evaluated candles and R1–R7 distribution;
- strategy candidates;
- assessments by status;
- risk-feasible opportunities;
- approved-under-assumptions;
- rejection reasons (stage/check id);
- unfilled and skipped opportunities;
- completed and unresolved trades (by censor reason);
- `statistics_reportable` (≥ 30 completed trades; a reporting rule, not significance);
- ambiguous exits and exit reasons;
- average holding (candles and hours).

**Separately for gross and (when costs are complete) net:**
- win rate;
- average win and loss R;
- expectancy (R per trade);
- profit factor (None without losses);
- cumulative R;
- maximum drawdown (R);
- cumulative % return at the 0.5% policy risk per trade (non-compounded, an arithmetic illustration).

**Labels:** `gross_only_cost_incomplete` or `gross_and_net_under_assumptions`. `aggregate()` produces rows comparable across symbols, timeframes and strategies, keyed by the configuration and dataset fingerprints.

## 8. Reproducibility (`config.py`)

`ExperimentConfig` holds:
- symbol, timeframe, decision period;
- strategy id and decision version;
- `DecisionParameters` (defaults recorded as "experimental, not validated");
- instrument price-scale assumptions;
- cost assumptions;
- simulation rules;
- the read-only `RISK_POLICY` values and risk-engine version.

`fingerprint()` is a SHA-256 of the canonical description. Every result carries the config fingerprint, the dataset fingerprint and the replay version.

## 9. Running it safely

```
python scripts/run_replay.py --candles C:\path\synthetic_or_approved.json --symbol EURUSD --timeframe H1 [--spread 0.00008] [--max-holding 48] [--out result.json]
```

- The script reads only the given file and writes only `--out`.
- It **refuses any path inside the project `data/` directory**, lexically first, so no filesystem access occurs for such a path.
- From Python: `johanna.replay.run_replay(candles, ExperimentConfig(...))`.
- The package is pure. Its tests forbid imports of live market, adapters, the journal, the API, the application, persistence, network modules, file I/O and clock reads.

## 10. Limitations

1. OHLC-only intrabar ordering, resolved conservatively.
2. Bid bars plus an assumed spread. Historical spreads are not modelled per candle.
3. No execution model beyond the next open: no slippage unless assumed, no partial fills or requotes.
4. Phase 4 account-level checks are not simulated.
5. Closure is by construction.
6. No peer symbols (as live).
7. One strategy (trend continuation). Strategies 2–4 remain blocked on parameters.
8. Running time is about 40 ms per evaluated candle on this machine. A full multi-year H1 replay is minutes per symbol.
9. **Synthetic validation only.** Results on real data will describe that data and configuration, not validated performance.

## 11. Next step (needs your approval)

TC-I2 needs all of the following:
1. Approve read access to the specific archive files (exact paths) in a dedicated replay phase.
2. Fix the training and out-of-sample periods in advance.
3. Run the unchanged baseline over 3 symbols × 3 timeframes with gross-only results.
4. Report the funnel, feasibility (with TC-I1) and gross R statistics, each with its sample size.

Net results need cost evidence or explicit, labelled assumptions.
