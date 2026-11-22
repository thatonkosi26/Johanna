# Johanna — Baseline Evaluation Protocol (TC-I2)

## Status (reconciled 2026-11-21): four separate decisions

| Decision | Status | Evidence |
|---|---|---|
| **Protocol parameters frozen for this research implementation** | **Frozen in code.** Periods, warm-up (660), boundary semantics, sample-size rule and 5% flag are `johanna.replay.config.FROZEN_PROTOCOL`. The EURUSDc H1 c1 and c2 conversions used exactly these parameters. | `src/johanna/replay/config.py`; dataset metadata `protocol` |
| **Formal user acceptance of this document** | **Not recorded. Pending.** The conversion briefs said to "keep the frozen windows", which uses the parameters. No explicit acceptance of this document as a whole has been given, and none is claimed here. | — |
| **Approval to register an experiment** (development or out-of-sample) | **Not given.** No registration exists. The canonical registry directory has not been created. | `EURUSDc_H1_baseline_v1_c2_pre_replay_readiness_report.md` |
| **Approval to run a replay** (development, exploratory on real data, or out-of-sample) | **Not given.** No replay has been run on real data. | same |

The 2026-11-20 status lines below are kept for the record. Where they say "PROPOSED", that refers to the document's formal acceptance, which is still pending.

**Status (2026-11-20):** **PROPOSED, awaiting your review.** Update later the same day:
- defects F-1 and F-2 are **fixed**: `JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md`, `JOHANNA_OOS_REGISTRATION_REPORT.md`;
- the periods and rules are encoded as `johanna.replay.config.FROZEN_PROTOCOL`;
- the §5 fingerprints are **superseded** (`REPLAY_VERSION` 2); the experiment identity is now fixed at registration;
- data acquisition: `JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md`.

**No replay has been run, and none may run under this protocol yet.**
- The approved archive cannot supply any of the nine combinations: `JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md`.
- The periods below are therefore a **pre-registered target** for a history you would supply. They are **not** a description of data Johanna holds.
- Every combination is currently **UNAVAILABLE**.

**Scope:** the existing T6 trend-continuation strategy, unchanged, on EURUSD, GBPUSD and USDJPY × H1, H4 and D1.

**Purpose of the baseline:**
- measure how often the strategy produces candidates;
- measure how often Phase 4 could construct a trade;
- report gross R outcomes.

It is not an optimisation, and its results will not be presented as net profitability.

## 1. Coverage and period table (nine combinations)

**Period semantics:**
- Boundaries are **decision times**: the close of the evaluated candle, which is its UTC open time plus one timeframe step.
- `start` is inclusive and `end` exclusive (`ExperimentConfig.start_utc` / `end_utc`).
- Warm-up is the 660 candles preceding each decision candle. They are used only as indicator history and are never evaluated.
- A candle's `t` is its **open** time. Its decision time is its **close** (open + 1 step). A run may read candles whose close is **at or before** `end`. A candle that closes exactly at `end` is readable for trade management only; it is never a decision. Of the first candle closing after `end`, only its open time is read (coverage).

**EURUSDc H1 boundaries with explicit open and close times (UTC)** (c2 dataset; independently verified, see `EURUSDc_H1_baseline_v1_final_independent_audit.md`):

| Candle | Open | Close | Development | Out-of-sample |
|---|---|---|---|---|
| First development warm-up | 2018-11-21 11:00 | 2018-11-21 12:00 | warm-up 1 of 660 | — |
| Last development warm-up | 2018-12-31 22:00 | 2018-12-31 23:00 | warm-up 660 | — |
| First development decision | 2019-01-02 00:00 | 2019-01-02 01:00 | decision 1 | — |
| First out-of-sample warm-up | 2023-07-25 11:00 | 2023-07-25 12:00 | decision | warm-up 1 of 660 |
| **Last development decision** | **2023-08-31 22:00** | **2023-08-31 23:00** | decision 29,084 | warm-up 660 |
| **Shared boundary candle** | **2023-08-31 23:00** | **2023-09-01 00:00** | **trade management only** (closes exactly at the end; never a decision) | **decision 1** |
| Last out-of-sample decision | 2026-10-30 20:00 | 2026-10-30 21:00 | — | decision 19,677 (no entry candle) |
| Boundary marker | 2026-11-01 22:00 | 2026-11-01 23:00 | — | open time read for coverage; prices never read |

Development decisions therefore close from 2019-01-02 01:00 **through 2023-08-31 23:00**. 2023-09-01 00:00 is the exclusive period end, not a decision close.

| Symbol | TF | Archive coverage today | Status | Data needed from | Warm-up (not evaluated) | Development [start, end) | Out-of-sample [start, end) |
|---|---|---|---|---|---|---|---|
| EURUSD | H1 | 83 candles, 2026-10-23 → 10-30, labels not UTC | **UNAVAILABLE** (insufficient; wrong time base) | 2016-01-01T00:00:00Z | The 660 candles before 2019-01-01T00:00:00Z (about 6 weeks) | 2019-01-01T00:00:00Z → 2023-09-01T00:00:00Z | 2023-09-01T00:00:00Z → 2026-11-01T00:00:00Z |
| EURUSD | H4 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | The 660 candles before 2019-01-01 (about 22 weeks) | same | same |
| EURUSD | D1 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | The 660 candles before 2019-01-01 (about 2.1–2.6 years) | same | same |
| GBPUSD | H1 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD H1 | same | same |
| GBPUSD | H4 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD H4 | same | same |
| GBPUSD | D1 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD D1 | same | same |
| USDJPY | H1 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD H1 | same | same |
| USDJPY | H4 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD H4 | same | same |
| USDJPY | D1 | none | **UNAVAILABLE** (no file) | 2016-01-01T00:00:00Z | as EURUSD D1 | same | same |

**Split:**
- Development is 1,704 days and out-of-sample 1,157 days: **59.6% / 40.4%** of the post-warm-up span 2019-01-01 → 2026-11-01. This is the preferred 60/40, rounded to a month boundary.
- The split is by timestamp only, with no random sampling.
- The same calendar boundaries apply to all nine combinations.

**Why these dates:**
- **D1 sets the earliest data date:** 661 D1 candles is about 2.1–2.6 years, depending on whether the server forms a Sunday bar. Data from 2016-01-01 completes the D1 warm-up well before 2019-01-01. The same start for every combination keeps the evaluation calendar identical.
- **The end** is the last complete month before this protocol (2026-11-01).
- **Out-of-sample** is the final chronological segment.

## 2. Period rules

1. **Warm-up:**
   - A decision is evaluated only when its candle has 660 earlier candles in the input *and* its decision time is in the period.
   - The framework enforces both conditions (`runner.run_replay`: the loop starts at index 660; `_in_period` skips the rest).
   - Warm-up candles produce no evaluation, assessment or trade.
2. **Development:**
   - Used only for data-quality checks and replay-mechanics checks: validator report, gap and R1 counts, sanity of levels and timestamps.
   - Its results are **not** used to change T6, TC1–TC6, Phase 4, costs or simulation rules, or to select combinations.
3. **Out-of-sample:**
   - Run once per combination, only after §6 is satisfied.
   - It is the primary baseline result.
4. **Coverage adjustments (if the supplied history differs):**
   - Boundaries never move to suit one combination.
   - If a combination cannot complete its warm-up before 2019-01-01, its development period starts at its first fully warmed decision. That shortened start is documented, and out-of-sample is unchanged.
   - If a combination cannot cover the full out-of-sample period, it is reported **unavailable**. Its period is not shortened and no data is extended.
5. **Gaps:**
   - Weekend and holiday closures are expected.
   - Unexplained gaps are never filled. The unchanged T3/T4 rules turn affected windows into R1, and the count of gap-caused R1s is reported.
   - If more than 5% of a period's evaluations are R1 because of unexplained gaps, the combination is flagged **data-quality-limited**.
6. **Sample size:**
   - R statistics are reported only where a period has **at least 30 completed simulated trades**.
   - Otherwise the period is reported as "insufficient sample", with counts only.
   - D1 is expected to fall short; that is a finding, not a reason to change the protocol.

## 3. Data requirements for the supplied history

- **Source:**
  - the live broker's (Exness) MT5 **bid** bars on the server's **UTC** clock;
  - other feeds or clocks must be converted before replay and documented. The replay never shifts time.
- **Timeframes:** H1, H4 and D1 exported natively, not resampled.
- **Coverage:** 2016-01-01T00:00:00Z to 2026-11-01T00:00:00Z, for each of the nine combinations.
- **Location:** outside the production `data/` directory. `scripts/run_replay.py` refuses `data/` paths.
- **Validation:** every file passes `replay.dataset.validate_candles` unrepaired. The dataset fingerprint and a file SHA-256 are recorded before any run.

## 4. Frozen experiment configuration

| Item | Frozen value |
|---|---|
| Strategy | Existing T6 trend continuation, `decision_version` 2 (P6.2b.8) |
| Parameters | `DEFAULT_DECISION_PARAMETERS`, unchanged; recorded as "experimental defaults, not validated" |
| TC1–TC6, T0–T5 | Unchanged code paths (`evaluate_market_snapshot_with_validation`) |
| Structural-target contract | Unchanged; Phase 4's `_target_check`, minimum strength 2, never lowered |
| Phase 4 assessment | Unchanged construction:<br>• stop beyond the confirmed swing by 0.25 × ATR14;<br>• target at the TC6 near edge;<br>• `_round_to_tick` rounding;<br>• gross ≥ 1:2 with a 1e-12 tolerance;<br>• `RISK_POLICY`: risk-engine version 4; 0.5% per trade; 2% daily; 1:2 minimum |
| Not simulated | Sizing, margin, the daily risk limit, account freshness, broker volume limits. Results are in R |
| Replay framework | `REPLAY_VERSION` 2 (was 1 when this table was written); window 661 candles; experiment identity version 3 (2026-11-21) |
| Decision timing | Decision at candle close; snapshot tick 0.5 s after close; bid = close |
| Execution | Next candle's open: BUY at ask (open + spread), SELL at bid. An entry already beyond the stop or target is recorded as unfilled |
| Same-candle stop and target | Stop first (loss), flagged `ambiguous_intrabar` |
| Gaps through levels | Stop gap exits at the open (worse than −1R). Target gap exits at the target, with no favourable gap |
| Holding | `max_holding_candles = None`: hold until the stop, the target or the last readable candle of the period. A trade still open there is `unresolved` (`censor_reason` `period_end` or `data_end`) and excluded from completed-trade metrics. ("`open_at_end`" was the 2026-11-20 name.) |
| Overlap | One simulated position per combination (`allow_overlap = False`); later candidates are recorded as `skipped_position_open` |
| Costs | **All unknown** (spread, commission, slippage, swap = `None`). Results are gross R at zero spread, labelled `gross_only_cost_incomplete`. No net figures |
| Instrument scale | EURUSD and GBPUSD: 5 digits, tick 0.00001. USDJPY: 3 digits, tick 0.001 (`DEFAULT_INSTRUMENTS`) |
| Data validation | `validate_candles`: strict, never repairs; gaps reported, not filled |

## 5. Configuration fingerprints

**Method:**
- `ExperimentConfig(symbol, timeframe, start_utc, end_utc, label).fingerprint()`.
- It is the SHA-256 of the canonical `describe()` JSON, with sorted keys and compact separators.
- It covers the replay version, period, strategy id and decision version, all T6 parameters, the read-only `RISK_POLICY` and risk-engine version, instrument scale, cost assumptions, simulation rules and the label.
- Every replay result also carries the dataset fingerprint (SHA-256 of the exact candle values).

> **Superseded (2026-11-20):** the values below were computed with `REPLAY_VERSION` 1 and no longer match the code. A registered experiment is now identified by its `experiment_id` (configuration plus data, period plan, provenance, timestamp semantics and code), computed when the real dataset is registered. Kept for the record only.

**Pre-registered fingerprints** for the periods in §1:
- labels: `TC-I2 baseline development (protocol 2026-11-20)` and `TC-I2 baseline out_of_sample (protocol 2026-11-20)`;
- computed 2026-11-20 on the current code; deterministic on repeat.

| Symbol | TF | Development | Out-of-sample |
|---|---|---|---|
| EURUSD | H1 | `sha256:d874ef047b4887da3f2a78d8a5fded60d9477a8a7b9d23eaf6190bd7cf925afa` | `sha256:8a0a73b58323f8a02a02904c80b5db4e9fc1591e15ea8cb7791dde7333e0355f` |
| EURUSD | H4 | `sha256:e015da23dba6eb80444d7702419d749083a5a0cffd3f2f60dfa67e4c59a08123` | `sha256:0b0d4ee0fb71aed43c6262ec09db615278da96913fb394d8318a89aa71b568ad` |
| EURUSD | D1 | `sha256:5edc170ad50465087a5126f56b4a916323cfed13967ee86a053a9112c2904d8a` | `sha256:e05efa72ad1cf2b478ca4dacc5c4f2174e070cbe76bbb57fda7f45a2d005e632` |
| GBPUSD | H1 | `sha256:de946c25803c75c6738a37ff49592d5b010e2b6c49cad929303c5e60a882c216` | `sha256:2f1dfb9259f9e71dd3ed987f88b6dc41b8a0960f86c36d66ad01fe86da6926a1` |
| GBPUSD | H4 | `sha256:afe9db642b5425a2d7fa34c46ca2803b167612dc414ecd2a6587637af6cdaddc` | `sha256:bb9d07e1e4fa83fbf2ca388a006194573eb2468ee4c99fbd63c3b518cef366ca` |
| GBPUSD | D1 | `sha256:ba62b771158abd5eeeb496c75eb885453c04942b2b5f43f2f69d46f0b9b88c9a` | `sha256:995477e7245dd0e0b128376cc8262e4ac95416a1a0ab152b1fda7f81fcb058e8` |
| USDJPY | H1 | `sha256:8f9aa90cdbc6b3222c041a26473ce381bbbdbc6b8f5d8c9bfc69dbb0f9f97250` | `sha256:dc3155dfa186460d1f0b0d78be4f2a0b85c8c6dfbb13855456a0852c80147b07` |
| USDJPY | H4 | `sha256:2147a367c0219a2841eab6d6e4bd2c793115aa9651cdf4e67b5bfb70df36bcba` | `sha256:dd2a46ea27e2e178cbd13646126fa1116485de03c33ded8493305aae9dc15acf` |
| USDJPY | D1 | `sha256:967db14eb18073817ec472071c41104ba400b304a639798834e338b7466bdf53` | `sha256:0e4633478f8ef8c2a6c31d5eb304f6357db8f9fc04fca06ae80cd4346f8690bb` |

**Fingerprints with no period** (periods unset; label `TC-I2 baseline (template, periods unset)`). Example: EURUSD H1 `sha256:b9937004d6af4cea1f86f361b3e9dc527ebb77b4f60fe9c6e57f4318034b3baf`.

Any change to code-level parameters, `RISK_POLICY`, the replay version or the assumptions changes the fingerprint. An out-of-sample result counts as a baseline result only if its `config_fingerprint` equals the value in this table.

## 6. Leakage and reproducibility safeguards: verification

| Requirement | Status | How |
|---|---|---|
| Periods chronological | **Enforced** | Timestamp boundaries on decision time (`_in_period`); input must be strictly increasing (`validate_candles`) |
| No future candle influences an earlier decision | **Enforced and tested** | Each decision sees only candles ≤ i. `test_replay_framework` prefix invariance: decisions are unchanged when later candles are removed or altered |
| Warm-up candles not counted | **Enforced** | The loop starts at index 660, and out-of-period candles are skipped before evaluation. Metrics count only evaluated decisions |
| Same input and configuration give identical results | **Enforced and tested** | Byte-identical JSON on repeat (determinism test) |
| Dataset identity and configuration fingerprint recorded | **Enforced** | Every result carries `dataset.fingerprint`, `config_fingerprint` and `replay_version` |
| Development observations cannot reach out-of-sample prices | **Fixed (F-1)**: candles closing after `end_utc` are never read; open trades are `unresolved` | `tests/test_replay_boundaries.py` |
| No threshold selected after viewing out-of-sample results | **Fixed (F-2)**, within the stated limits: immutable registration, a single claimed run, a run-time guard on the frozen window | `tests/test_replay_registration.py` |

**Update 2026-11-21: additional safeguards.** These were implemented after the independent boundary audit; details are in `docs/JOHANNA_OOS_REGISTRATION_REPORT.md` §Update 2026-11-21:

| Requirement | Status | How |
|---|---|---|
| Exact broker symbol for **every** role | **Enforced and tested** | `scripts/run_replay.py` checks `metadata.instrument.broker_symbol` against the mandatory `--broker-symbol` for exploratory, development and out-of-sample runs and for registration. `EURUSDc` ≠ `EURUSD` ≠ `EURUSDm`, case-sensitive. |
| Development runs need a matching registration | **Enforced and tested** | The identity is recomputed from the actual dataset, configuration and code and must equal a current registration. Stale, superseded or modified registrations are refused. |
| One canonical registry (Q-3, B-3) | **Enforced and tested** | `replay_registry.CANONICAL_REGISTRY`. Any other directory is refused, and the CLI has no `--registry` option. |
| A claimed out-of-sample run is final (Q-3) | **Enforced and tested** | Once a combination's out-of-sample run is claimed, no further out-of-sample registration (new or superseding) and no further claim is accepted through the ordinary flow. No administrative override exists in code. |
| Exploratory runs exclude out-of-sample data (Q-4) | **Enforced and tested** | A run without a claimed out-of-sample registration may not read any candle closing after 2023-09-01T00:00Z, whether as decision, warm-up, trade management or marker prices. It is refused on open times alone, before any price is read. |
| Implementation fingerprint scope (Q-5) | **Extended** | It now also covers `replay_registry.py` and `scripts/run_replay.py`. The full list and its limits are in `docs/JOHANNA_OOS_REGISTRATION_REPORT.md`. |

The F-1 and F-2 texts below describe the state on 2026-11-20 before the fixes. Their "control until fixed" paragraphs are historical.

**Defect F-1: simulation reads past `end_utc`.**
- `_in_period` limits *decisions*, but `simulate` follows an open trade to the end of the input.
- A development run given the full 2016–2026 file would therefore read out-of-sample prices for trades opened near 2023-09-01.
- This is not look-ahead inside a decision, but it breaks "out-of-sample untouched".
- **Control until fixed:** a development run receives only candles that close at or before 2023-09-01T00:00:00Z (truncated input). Trades still open at the boundary are `open_at_end` and excluded.
- **Proposed fix** (needs your approval, `src/` and tests only, no trading logic): stop the simulation at the period's `end_utc` and record such trades as `open_at_period_end`.

**Defect F-2: no out-of-sample lock.**
- The framework records fingerprints but cannot stop someone from re-running out-of-sample with altered settings.
- **Control:**
  - the §5 fingerprints are pre-registered;
  - the out-of-sample period is run once per combination;
  - any further out-of-sample run is reported as an additional, labelled variant, never as the baseline.
- **Proposed enhancement** (needs approval): a guard in `scripts/run_replay.py` that refuses an out-of-sample period unless the fingerprint matches a pre-registered value.

**Brief's stop condition:** the framework cannot itself enforce two of the conditions (F-1, F-2). So, as the brief requires, this is reported and **no replay is proposed until you choose** either the procedural controls above or the fixes.

## 7. Execution sequence (after approval)

> **2026-11-21:** steps 1 and 2 are partly done for EURUSDc H1. The history is supplied and converted (c2), and the fixes are approved and implemented. Step 3 now means **registered** development runs: the full c2 dataset is used, and the period planner, not truncated input, limits reading. Every step from registration onwards still needs your separate, explicit approval.

1. **Supply the history**, outside `data/`. Record the file SHA-256 and the `validate_candles` report per combination.
2. **Approve the corrected scope** (§8). Choose the procedural controls for F-1/F-2 or approve the fixes.
3. **Development runs** (truncated input): data and mechanics checks only. Report the validator, gap-caused R1 share and sanity checks. Report **no performance**.
4. **Confirm the freeze:** this document and the §5 fingerprints are unchanged.
5. **Out-of-sample runs**, once per combination. Report:
   - the funnel (R1–R7, candidates, assessments by status, rejection reasons, unfilled, skipped, completed, open at end);
   - gross R statistics with sample size, labelled cost-incomplete.
6. **Report:** the baseline describes this data and configuration only. It does not validate the strategy.

## 8. Decisions needed from you

| ID | Decision |
|---|---|
| D4a | **Data source.** The approved archive cannot support the baseline. Options:<br>(a) you export Exness MT5 history (UTC server) for the nine combinations to files outside `data/`. A small offline converter to the replay JSON format would then be needed: new script, approval required;<br>(b) import exports into a **separate**, non-production `ParquetBarStore` root with the existing `python -m johanna.ingestion --root <path outside data/>`, plus a small replay loader for that store;<br>(c) a third-party feed (e.g. HistData M1, fixed EST): not recommended, because it is a different price feed and needs resampling |
| D4b | Approve the periods in §1 (or other dates), the sample-size rule (≥ 30 completed trades) and the 5% data-quality flag. **2026-11-21:** these values are frozen in code and used by the conversions; formal acceptance of this document is still pending (see Status) |
| D4c | **Resolved 2026-11-20:** you approved the two fixes, now implemented and tested |
| D4d | Keep costs unknown (gross-only, the default), or add an explicitly labelled spread assumption as a separate variant (never the baseline) |
| D4e | The legacy collector bars (labels not UTC; `JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md` §3): no action in this phase. They also affect the CACHED archive fallback; whether and how to correct them is a separate decision. Note: `collectors._refuse_legacy_mt5_data` refers to `python -m johanna.mt5_timestamp_migration` and `docs/mt5-timestamps.md`, but **neither exists** in this checkout |
