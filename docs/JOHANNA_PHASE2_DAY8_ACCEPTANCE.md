# Johanna Phase 2, Day 8: final acceptance and feature-freeze preparation (2026-12-03)

**Status in one line (updated 2026-12-03, §8).** Final verification passed. **Phase 2 is ACCEPTED (Days 7 and 8), and feature contract v1 is FROZEN.** D-C2 is done (comment-only), L-P1 stays `mitigated` with the contract as its resolution, and H4 Option B is approved but not implemented. The text below §8 is the original Day 8 preparation record. Where it says "pending", §8 records the outcome.

| Stage | State |
|---|---|
| Harness permission (`scripts/feature_freeze_gate.py`) | **PERMITTED** on Python 3.13.3 and 3.11.8 (§6). This is a precondition only. |
| Feature contract v1 prepared | **Yes**: §3 describes the implementation as it is. |
| User acceptance of the contract and of Phase 2 | **Given** (conditional approval, then final verification passed, §8) |
| Feature freeze formally declared | **Yes, FROZEN (2026-12-03, §8.2.1)** |

No strategy logic, parameter, risk policy, execution permission, threshold or production source file was changed. The changes in this task are:
- one new test file, the L-P1 contract evidence;
- two M15 scenarios added to the feature harness;
- the gate's module list now includes the L-P1 evidence, with its pinned test updated;
- documents.

All test data is synthetic.

---

## 1. Audit (read-only, before any change)

**Sources read:**
- the roadmap tracker (state v19);
- `JOHANNA_CURRENT_STATUS.md` and `JOHANNA_OUTSTANDING_WORK_REGISTER.md`;
- `phase2-multi-timeframe-interface-design.md` (§5–§19);
- `JOHANNA_M15_IMPLEMENTATION.md`;
- the T1–T6 modules (`closure`, `snapshot`, `continuity`, `sessions`, `window`, `recency`, `engine`, `indicators`, `structure`, `volatility`, `features`, `conditions`, `decision`, `timeframes`, `strategy_context`);
- `tests/feature_harness.py`, `tests/test_feature_prefix_invariance.py`, `scripts/feature_freeze_gate.py` and the related tests.

### 1.1 Complete

- **Days 1–6 accepted:** tracker `T2026-11-30` to `T2026-12-05` are ACCEPTED.
- **Day 7:** harness and gate built (`T2026-12-06`). Its status is **COMPLETED, not ACCEPTED**: the tracker still awaits your acceptance of the Day 7 card. This brief does not record one, so it is left as it is.
- **L-P3:** `resolved`, with a completed independent review (2026-12-03). The v2 oracle is preserved: `25298957cdb3db0d4050fa5aac091451f5e942d302e3fd68e6dea1cfcc220815`.
- **M15:** implemented in source (`JOHANNA_M15_IMPLEMENTATION.md`). Accepted at source level by the independent review, as you reported it in this brief; the repository holds no review record of its own.

### 1.2 Inconsistencies found

| # | Finding | Handling |
|---|---|---|
| I1 | The prefix-invariance harness and the freeze gate covered only H1/H4/D1 (`STEP`, `SCENARIOS`), although M15 is a T6 timeframe. M15 causality evidence lived only in `tests/test_m15.py`, outside the gate. | **Fixed (test-only):** two M15 scenarios were added to the harness (`m15_midweek`, `m15_after_weekend`; both accepted R6 windows, the second spanning a weekend gap). Every harness test now runs on M15. |
| I2 | `closure.py` says the 60 s grace allows for the system clock leading the server "by up to the time-base tolerance". T2's positive tolerance is **120 s**, so the comment is inaccurate (the root of L-P1). | **Corrected in the approved finalisation (§8, D-C2).** The edit is comment-only: identical AST, both values unchanged. |
| I3 | Design doc §12 says L-P2 is "Unresolved (no T5/T6 prefix harness)". That is historical: the harness exists, and L-P2 is `by_design` in the register. | Recorded here. §12 is a historical table. |
| I4 | The "Strategy state" rows near the top of `JOHANNA_CURRENT_STATUS.md` predate the four-strategy implementation (already flagged in the L-P3 row). | Recorded. Not rewritten here: that is outside Day 8's scope. |
| I5 | The H4 → M15 alignment tests (`test_m15.py`, `test_htf_context.py`) are not gate modules. | Recorded as a limitation (§3.11). H4 is context only and feeds no decision, so these tests guard no frozen decision input. Making them gate modules is part of the H4 decision (§4). |
| I6 | The previous M15 full regression was **not entirely green**: Python 3.11.8 had 1 failure, a browser sign-in timeout that passed 3/3 when re-run in isolation. | Stated as such (§6.4). Not reclassified. |

### 1.3 Open before the freeze

The feature freeze needs your acceptance of contract v1. Two decisions are attached to it:
- L-P1 handling (§2.1);
- the comment correction (D-C2).

The H4 role (§4) is **not** a prerequisite. The contract freezes H4 as context only. Any later H4 role is a documented, versioned change after the freeze, as the Day 8 card requires ("Changes after the freeze need a documented decision").

---

## 2. Feature risks L-P1 to L-P4

| Risk | Register status (unchanged) | Conclusion of this review |
|---|---|---|
| L-P1 closure grace vs T2 tolerance | `mitigated` | **No integrity or lookahead risk; availability effect only.** No code change needed. Resolution by documented contract is proposed (your decision). |
| L-P2 EMA/Wilder window-start dependence | `by_design` | Remains, as a reproducibility property, not lookahead. Contract rule: the window start is pinned (§3.7). |
| L-P3 Range Reversal decision-time levels | `resolved` (reviewed 2026-12-03) | Unchanged. The v2 oracle is preserved. |
| L-P4 S/R clustering uses the latest ATR | `mitigated` | Remains latent. Causal at the decision time; event-time consumers use `levels_at`. Production does not call the non-causal `level_before`. |

### 2.1 L-P1 investigation

**Implementation:**
- T1b (`closure.classify_closure`, single authority, also re-applied by E1) gives:
  - `tick_observed` when the server's latest tick is at or after the candle close;
  - otherwise `clock_only` when the T1 retrieval clock (the PC) is at or past close + 60 s;
  - otherwise `forming`.
- T2 (`snapshot.clock_from_tick`) calls the clock `verified` when the snapshot tick's age at retrieval is between −60 s and +120 s.

**Original rationale:** the grace exists so that a candle without a later tick is not called closed just because the PC clock has passed its close. The comment assumes the PC leads the server by no more than the T2 tolerance, but the grace (60 s) is half of that tolerance (120 s). With the PC 60–120 s ahead, and no tick yet past the close, a candle the server is still forming is labelled `clock_only`. This was demonstrated on Day 7 by `test_lp1_clock_only_under_60_to_120_s_skew_is_contained`.

**The two values serve distinct purposes:**
- The grace separates `forming` (not yet closed) from `clock_only` (assumed closed, without evidence).
- The tolerance decides whether the snapshot tick is consistent enough with the PC clock to call the clock verified. A larger age also covers quiet markets, not only skew.

They are compatible because of one fact: **neither label the grace can produce is ever trusted.**

| Evidence | What it shows |
|---|---|
| Code, `closure.py` | `tick_observed` depends only on server evidence (`latest_tick >= close`), never on the PC clock. The grace only chooses between `forming` and `clock_only`. |
| Code, `window.py` | T4 `accepted` requires every window candle to be `tick_observed`. `clock_only` → `clock_only_closure` (provisional); a forming candle inside the window → FAIL; the newest forming candle is excluded. |
| Code, `decision.py` | A provisional window → R2: diagnostic only, `market_condition.trusted = false`, opportunity `not_evaluable`. All four strategies are `not_evaluable`, and the coordination is `NOT_EVALUABLE`. |
| `tests/test_lp1_closure_contract.py` (new, 106 tests, synthetic) | **C1:** for 13 skews (0–240 s) × 6 server-tick offsets × 7 server-time steps, `tick_observed` holds exactly when the server tick is at or after the close. **C2/C3:** end to end through T1 labels, T2, T4/E1 and T6, for every skew: either the window is not accepted (R1/R2, never trusted), or every candle in it closed on the server. With the same server state, skew 30 s → the previous candles are accepted, and skew 90 s → provisional R2. |
| Existing `test_lp1_clock_only_under_60_to_120_s_skew_is_contained` | The risk and its containment, unchanged. |

**Conclusion:**
1. The two timing values serve distinct purposes and are compatible.
2. There is **no correctness or data-integrity risk** to any trusted analysis, decision, strategy result or risk proposal. Under 60–120 s skew the effect is **availability**: the newest candle makes the window provisional (R2) until a server tick past the close arrives, instead of the window being accepted on the previous candle.
3. **No code change is necessary**, and no threshold was changed.
4. L-P1 can be resolved by an explicit documented contract (§3.4 C-CLOSURE-1 to 3) without any change in behaviour.

**Status handling.**
- The gate's register defines `resolved` as "a separately reviewed fix". No fix exists or is needed, so relabelling L-P1 `resolved` would misuse that status.
- L-P1 therefore **stays `mitigated`** in the register. Its note now points at the contract evidence.
- The new evidence module is a **gate module**: any failure blocks the freeze, so the documented contract cannot drift from the code unnoticed.
- How to close the decision is yours (D-L1, §7).

**Evidence still missing:**
- The real PC-versus-server skew distribution. It needs an authorised read-only MT5 measurement over time.
- That evidence bears only on how often the availability effect occurs, not on safety.
- A further dependency, tracked separately (T0): `tick_observed` relies on the server-time → UTC conversion (`ServerClock`) being correct.

### 2.2 L-P2, L-P4

**L-P2:**
- `test_lp2_values_depend_on_window_start_but_never_on_the_future`: a window starting 40 candles earlier changes EMA200 by less than 1%.
- The pipeline pins the window to the newest `required_candles()` closed candles, so more history gives identical T5/T6 output.
- **It remains** (it is not removed and not downgraded): T5 values are only reproducible for the same window start. The contract makes this explicit (§3.7, C-WINDOW-2).

**L-P4:**
- T5 `cluster_levels` uses the latest ATR of the window as its tolerance. That is causal at the decision time.
- `strategy_contract.opposing_level` reads those decision-time levels at the decision time.
- Event-time consumers (Breakout, Sweep, Range v2/v3) use `levels_at`, whose tolerance is the ATR known at that moment (`test_lp4_event_time_levels_never_use_later_atr_or_pivots`).
- `level_before`, which is not causal, is used only in tests.
- **Remains latent (mitigated).** A future consumer must not judge an earlier event with decision-time clusters (C-LEVELS-2).

---

## 3. Feature contract v1 (PREPARED, not frozen)

### 3.1 Scope and identity

The contract covers T1–T6, the shared strategy context's market inputs and the HTF context view, **as implemented on 2026-12-03**.

**Contract identity:**
- the versions below;
- the parameter sets below;
- the sha256 of every module listed in the evidence package (`04_hashes/contract_v1_modules.sha256`).

| Component | Version constant |
|---|---|
| T2 snapshot | `SNAPSHOT_VERSION = 1` |
| T3 peer evidence | `PEER_EVIDENCE_VERSION = 1` |
| T4 window | `WINDOW_VERSION = 2` (eight dimensions, including E1 recency) |
| E1 recency | `RECENCY_VERSION = 1` |
| T5 analysis | `ANALYSIS_VERSION = 1` |
| T6 features | `FEATURES_VERSION = 1` |
| T6 decision | `DECISION_VERSION = 2` (= `trend_continuation@v2`) |
| HTF layer | `TIMEFRAMES_VERSION = 1` |
| Strategy context | `CONTEXT_VERSION = 1` |

- **Timeframes:** `SUPPORTED_TIMEFRAMES = ("M15", "H1", "H4", "D1")`. M5 and M1 are not supported.
- **Parameters:** `AnalysisParameters` (T5) and `DecisionParameters` (T6) defaults, as listed in §3.7–§3.8. They are **experimental and not validated**: the contract freezes their *definitions and current values*, not their adequacy.

### 3.2 Time

- **UTC everywhere.**
- A candle is identified by its **open time** `t`; its close is `t + step` (M15 900 s, H1 3600 s, H4 14400 s, D1 86400 s).
- Server epoch values are converted to UTC by `ServerClock` (IANA zone plus whole-hour shift; the default is UTC).
- The session calendar is `EXNESS_T0_PROVISIONAL`, which is provisional.
- An analysis's `as_of_utc` is the **close time of the newest window candle**. The decision refers to that close. Nothing after it is used.

### 3.3 T1: bars

- Per-bar OHLC checks (`check_bars` / `ohlc_issues`) set `valid` and `issues`.
- Identical duplicates are collapsed; conflicting duplicates are rejected and reported.
- The closure label follows C-CLOSURE-1 (§3.4).

### 3.4 Closure contract (resolves the L-P1 question; no behaviour change)

- **C-CLOSURE-1:**
  - `tick_observed` ⇔ a server tick at or after the close;
  - `clock_only` ⇔ no such tick, and the T1 retrieval clock is at or past close + 60 s (`COMPLETION_GRACE`);
  - `forming` otherwise.
  - The PC clock never produces `tick_observed`.
- **C-CLOSURE-2:** only `tick_observed` candles can form an `accepted` window. `clock_only` or `unknown` makes it provisional (R2: diagnostic, untrusted, never a candidate). A forming candle inside the window fails it, and the newest forming candle is excluded.
- **C-CLOSURE-3:** the grace (60 s) and the T2 tick-age tolerance (−60 s to +120 s) are independent quantities. With PC/server skew above 60 s the effect is reduced availability (R2 instead of acceptance on the previous candle), never a trusted analysis containing an unclosed candle.
- **Enforcement:** `tests/test_lp1_closure_contract.py`, a gate module.

### 3.5 T2: snapshot freshness (`SnapshotLimits`, provisionally approved)

| Limit | Value |
|---|---|
| tick vs bars retrieval | 2 s |
| clock vs bars | 30 s |
| max snapshot age at analysis | 5 s |
| verified tick age | −60 s to +120 s |

- **States:** `live`, `provisional` or `refused`.
- **Refused:**
  - `snapshot_too_old`;
  - `inconsistent_timestamps`;
  - `clock_mismatch`.
- **Provisional:**
  - `clock_stale_ticks` (tick older than 120 s: market closed or quiet);
  - `clock_unverified`;
  - `invalid_bars_present`;
  - conflicting duplicates.

### 3.6 T3/T4/E1: continuity and window validation

- **T3** classifies each gap between consecutive candles against the session calendar:
  - scheduled closures and rollover are explained gaps;
  - an unexplained gap is `gap_unknown`;
  - peer evidence from the other configured pairs can show a market-wide gap.
- **T4 window:** the newest `required_candles()` (661) closed candles. The newest candle is left out only while forming. The window is never silently shortened.
- **T4 dimensions** (each pass, provisional or fail):
  - price;
  - timestamps;
  - closure;
  - continuity;
  - completeness;
  - snapshot;
  - session candles (T4.1);
  - recency (E1).
- **T4 verdict:** any fail → `rejected`; else any provisional → `provisional`; else `accepted`.
- **E1 recency:** the newest closed slot the calendar requires must be present, and the closure labels must be ones T1 could have produced (`clock_closure_premature`, `closure_precedence_mismatch`).

**Defect behaviour** (verified on M15 in `test_m15.py`, and on H1/H4/D1 in the Day 6/7 suites):

| Input defect | T4 / T6 | Strategies / coordination |
|---|---|---|
| Missing history (fewer than 661 closed candles) | `insufficient_history` → R1 `NO_TRADE` | all `not_evaluable` / `NOT_EVALUABLE` |
| Stale snapshot (> 5 s) | `snapshot_too_old` → R1 | same |
| Quiet or closed market (tick > 120 s) | `clock_stale_ticks` → provisional → R2 | same |
| Identical duplicate candles | collapsed, `identical_duplicates_collapsed` → R2 | same |
| Misaligned timestamp (off the timeframe grid) | `invalid_timestamps` (+ gap codes) → R1 | same |
| Gap inside an open session | `gap_unknown`, `closed_history_gap` → R1 | same |
| Forming candle inside the window | FAIL → R1 | same |
| `clock_only` candle | provisional → R2 | same |
| Closed history behind the tick | `closed_history_behind_tick` → R1 | same |

### 3.7 T5: indicators and structure (`AnalysisParameters`)

| Feature | Definition | Unit |
|---|---|---|
| EMA 20/50/200 | Seeded with the SMA of the first `p` closes, then `α·close + (1−α)·EMA`, with `α = 2/(p+1)` | price |
| RSI14 | Wilder: initial averages are simple means of gains/losses 1..p, then `(avg·(p−1)+x)/p` | 0–100 |
| ATR14 | Wilder: `TR = max(H−L, \|H−C₋₁\|, \|L−C₋₁\|)`; SMA of TR 1..p, then Wilder smoothing | price |
| ADX14, +DI, −DI | Wilder | 0–100 |
| Convergence | Seed-weight proxy `(1−α)^n < 0.01`. A value is `available` only when converged, else `not_converged` or `insufficient_history`. | — |
| Swing pivots (`swing_k = 2`) | High: strictly above the 2 preceding highs and ≥ the 2 following ones (lows mirrored); only the first candle of a plateau qualifies. **Confirmed only when candle `i+2` has closed; `confirmed_at_utc` is that close.** Pending pivots are never used. | price, time |
| Support/resistance | Confirmed lows and highs clustered separately; tolerance `0.25 × latest window ATR` (L-P4); level = mean of members; strength = member count | price, count |
| Volatility regime | Percentile (mid-rank) of the latest converged ATR against the 100 preceding ATR values; `<25` low, `25–75` normal, `>75` high | percentile |

- **C-WINDOW-1:** T5 runs on the T4 window only. No candle after `as_of_utc` is read.
- **C-WINDOW-2 (L-P2):** values depend on the window start. The window is pinned to the newest 661 closed candles. A change to `required_candles()` (periods, lookbacks, tolerance) changes values and is a versioned contract change.
- **C-LEVELS-1:** a pivot is usable at time `T` only if `confirmed_at_utc ≤ T`.
- **C-LEVELS-2 (L-P4):** decision-time clusters may only be used at the decision time. Events before it must use `levels_at`, which uses the ATR known at that moment.

### 3.8 T6: features, conditions, decision (`DecisionParameters`)

**Features:**
- price: the latest close;
- the latest EMA20/50/200, ATR14, RSI14 and ADX14;
- `slope50 = (EMA50ₙ₋₁ − EMA50ₙ₋₁₋₅) / ATRₙ₋₁`;
- the pullback window: the last 5 closed candles;
- swing sequence from confirmed pivots;
- location zones `[low − 0.25·ATR, high + 0.25·ATR]` for levels of strength ≥ 2;
- the TC6 clearance level.

A consistency check recomputes EMA20/50/200 and ATR14 and requires exact equality with T5.

| Condition | Rule (role) |
|---|---|
| trend_regime (core) | ADX ≥ 25 and `\|slope50\|` > 0.25 → trending; ADX ≤ 20 and flat → ranging; else transitional |
| directional_bias (core) | Four votes: close vs EMA50, EMA20 vs EMA50, +DI vs −DI, slope50 vs ±0.25. **Unanimous** → bullish or bearish; both directions present → conflicting; else neutral. No majority vote. |
| trend_strength (context) | ADX: < 20 weak, < 25 moderate, ≤ 40 strong, > 40 extended |
| volatility (context) | The T5 regime |
| momentum (context) | RSI ≥ 70 overbought, ≤ 30 oversold, else neutral |
| location (context) | Expanded zones containing or nearest to the price |
| swing_structure (context) | From confirmed pivots only |

**Decision table:**
- **R1** gate failure (provenance, freshness, T5 status, structure, consistency) → `NO_TRADE`.
- **R2** provisional window → `NO_TRADE` (diagnostic, untrusted).
- **R3** core condition undetermined.
- **R4** conflicting bias or swing-context veto.
- **R5** required setup input unavailable.
- **R6** `MARKET_CONDITION`.
- **R7** `TRADE_CANDIDATE`.

`actionable` is always false.

### 3.9 Warm-up and minimum history

`required_candles()` = **661** closed candles. The service requests 662, one extra for a possibly forming candle. The same count applies on every timeframe:

| Timeframe | 661 candles ≈ |
|---|---|
| M15 | 6.9 trading days |
| H1 | 27.5 trading days |
| H4 | 110 trading days |
| D1 | 661 trading days (about 2.6 years) |

Warm-up (convergence) is distinct from evaluation coverage and validation depth. Neither of those is established for any timeframe in this contract (`JOHANNA_M15_IMPLEMENTATION.md` §D).

### 3.10 Strategy context inputs

- The four strategies read the shared `StrategyContext`, built from the T6 result and capture.
- Strategy outcomes `qualified`, `not_qualified`, `not_applicable` and `not_evaluable` are distinct.
- The coordinator's six final states include `NOT_EVALUABLE`, and it uses no voting and no priority.
- An R1 or R2 analysis makes every strategy `not_evaluable`. This is never a rejection and never qualified.
- Strategy rules and versions are **outside** this feature contract. They are recorded here only as consumers: TC v2, BR v1, RR v3 (v2 reproducible), LS v1.

### 3.11 Multi-timeframe alignment (HTF view)

- Design rules A1–A12 and M1 apply.
- **Implemented relation:** H4 → M15 only, as the envelope's `htf_context`, with `role: "context"` and `used_by_decisions: false`.
- `available` only when **all** of these hold:
  - the H4 window is T4-accepted (so all candles are `tick_observed`);
  - no H4 candle closing after the M15 decision close is used, and one closing exactly at it is used;
  - lag 0;
  - not a partial-session candle;
  - a UTC-proven server clock.
- Otherwise it is `unavailable`, with reasons and no states (never a default direction).
- **C-HTF-1:** H4 context does not enter any T6 decision, strategy, coordination or risk input under contract v1.
- **Evidence:** `test_m15.py` and `test_htf_context.py`, outside the gate (I5).

### 3.12 Fail-closed and provenance

- **Provenance:** `constructed`, meaning the production entry point deep-copies and validates the snapshot, or `supplied`, meaning checks P1–P10 only.
- `context_id` is a deterministic content hash, with no clock, counter or random value.
- An unknown or unverifiable input is `unavailable` or `not_evaluable` with reasons, never a default value (rule M1).

### 3.13 Change control (after the freeze)

Any change to a listed module's behaviour, a version constant, a parameter default, `required_candles()`, the closure, freshness or alignment rules, or the timeframe set needs all of the following:
- a documented decision;
- a version bump of the affected component;
- a passing gate.

A source-hash difference against `contract_v1_modules.sha256` identifies such changes.

### 3.14 Known limitations (carried into v1)

1. **L-P1:** availability effect under 60–120 s skew (§2.1). Not an integrity risk.
2. **L-P2:** window-start dependence (C-WINDOW-2).
3. **L-P4:** decision-time clusters (C-LEVELS-2).
4. The session calendar T0 is provisional, and server-time → UTC correctness is assumed.
5. All parameters are experimental and unvalidated. No timeframe, and M15 least of all, has empirical validation. M15 has synthetic test coverage only.
6. M15's count-based lookbacks cover ¼ of the H1 time span (`JOHANNA_M15_IMPLEMENTATION.md` D2).
7. H4 is context only (§4).

---

## 4. H4 role for M15: decision analysis

### 4.1 What exists

- H4 is built causally and shown beside each M15 analysis.
- No strategy declares a `TimeframeRequirement`, so H4 influences nothing.
- The designed interface (design doc §5.2) offers two roles:
  - `context`: recorded, may add a caution, never decides;
  - `gate`: an unavailable or failed HTF view makes the strategy `not_evaluable`, and a contradiction is judged by the strategy's own rule.
- A declared requirement becomes part of the strategy's `parameter_fingerprint`. Adopting any role is therefore a **versioned strategy change**: new versions TC v3, BR v2, RR v4 and LS v2, with distinct journal identities.

### 4.2 Options

| Option | Causality | Strategy independence | Coordination | Explainability | Testing |
|---|---|---|---|---|---|
| **A. Display-only** (today) | Proven (A1–A12) | Untouched | Untouched | H4 is shown but never explains a decision | Done (`test_m15`) |
| **B. Informational input per strategy** (`role="context"`; each strategy records H4 states in its evidence and may add a caution such as "H4 bias opposes", without changing its outcome) | Same proof; the HTF view must be passed through the `mtf` hook already present | Each strategy declares its own needs; no shared rule | Unchanged inputs; cautions are visible in each record; no ranking change unless separately approved | Good: every record says what H4 showed and whether it agreed | Per-strategy version tests; "H4 unavailable → caution only" tests; prefix invariance through `mtf`; HTF tests become gate modules |
| **C. Strategy-specific qualification/filter** (`role="gate"` per strategy, with each strategy's own rule, e.g. TC requires H4 bias not opposing) | Same proof, but an unavailable H4 now blocks (`not_evaluable`), so H4 data quality becomes a qualification dependency | Preserved if each rule is per-strategy and justified separately; Range and Sweep reversals may legitimately trade against H4 | Fewer candidates; disagreement resolved inside each strategy, not by the coordinator | Clear per-strategy reasons | As B, plus the rule's own pass/fail tests and historical evidence for each threshold |
| **D. Universal veto / directional gate** (no strategy may qualify against H4 direction) | Same proof | **Breaks independence:** one rule overrides four strategies, including reversal setups whose premise is counter-move | A hard-coded priority of H4 over every strategy (the arbitrary restriction the brief excludes) | Simple to state, but hides per-strategy logic | Easy to test; no evidence it is right for reversals |

### 4.3 Recommendation (pending your approval)

**Option B: informational input per strategy, `role="context"`, caution-only.** It is the least restrictive design in which H4 genuinely informs M15 analysis:
- Each strategy's record carries H4 regime, bias and swing state, and whether they agree with the setup direction. An unavailable H4 view adds a caution and never blocks.
- There is no majority vote and no universal veto. The coordinator and Phase 4 see the cautions without H4 deciding.
- It fits your intended architecture: H4 establishes overall direction and context, while M15 decides structure, evaluation and entry.

B also provides the recorded evidence that would be needed to justify any later move to option C for a particular strategy. C would then be a separate decision per strategy, backed by historical evidence. Option D is not recommended.

**Not implemented.**
- Adopting B needs your approval. It brings new strategy versions and its own tests and regression, and it belongs to a later phase.
- Until then, contract v1 freezes H4 as context only (C-HTF-1). The decision is **PENDING USER APPROVAL** (D-H4, §7).

---

## 5. M15 reconciliation

| Item (from `JOHANNA_M15_IMPLEMENTATION.md`) | Reflected in the contract | Verified |
|---|---|---|
| M15 admitted to the existing pipeline (T5 gate) | §3.1 timeframes | `test_m15` gating; harness M15 scenarios |
| T1–T6 semantics and candle counts unchanged on M15 (661 / 662) | §3.7–§3.9 | Harness: every feature prefix-invariant on `m15_midweek` and `m15_after_weekend` |
| H4 context availability and fail-closed alignment | §3.11 | `test_m15`: stale, partial, read failure, missing or non-UTC clock |
| Strategy versions and rules unchanged (TC 2, BR 1, RR 3 with v2 reproducible, LS 1) | §3.10 | `test_m15`; strategy files unchanged since the M15 report (hashes in the evidence) |
| M15 risk approval limitation: no holding-period assumption means no approval with production cost terms | Outside the feature contract (risk); restated in §7 | `test_m15::test_m15_with_production_cost_terms_is_never_approved` |
| M15 has synthetic coverage only | §3.14 (5) | — |

No M15 parameter value or holding-period assumption was invented. No strategy version or parameter changed.

---

## 6. Verification

### 6.1 Source-tree hashes

- `src/`, `tests/` and `scripts/` were hashed before and after the verification runs. Result: **identical** (`logs/tree_stable.txt`).
- The full manifests are in the evidence package (`day8_before.sha256`, `final_after.sha256`).
- **Changed since the start of Day 8:**
  - `tests/feature_harness.py`;
  - `tests/test_feature_freeze_gate.py`;
  - new `tests/test_lp1_closure_contract.py`;
  - documents.
- **No file under `src/` changed.**

### 6.2 Commands

```
<venv>/Scripts/python.exe scripts/feature_freeze_gate.py                       # .venv = 3.13.3, .venv311 = 3.11.8
<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider <37 targeted Phase 2 modules> --junitxml=...
.venv/Scripts/python.exe -m ruff check src tests scripts
.venv/Scripts/python.exe -m ruff format --check src tests scripts
```

The targeted modules are:
- the L-P1 contract, M15, harness, gate and Range Reversal event-time and version tests;
- HTF, closure, bar checks, snapshot, sessions/continuity, session candles, peers, recency and window tests;
- data integrity, engine, indicators, structure/volatility and every T6 module;
- state vocabulary and market analysis;
- strategies, causality, ATR window, identity, interface, records and integration;
- trend integration, the structural target contract and shadow peer continuity.

### 6.3 Results

| Run | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Feature-freeze gate (harness: `test_feature_prefix_invariance`, `test_range_reversal_event_time`, `test_lp1_closure_contract`) | **345 passed, 0 failed, 0 skipped**; `FEATURE FREEZE (harness criterion): PERMITTED`; exit 0 | **345 passed, 0 failed, 0 skipped**; PERMITTED; exit 0 |
| 37 targeted Phase 2 modules | **1,918 passed, 0 failed, 0 skipped**; exit 0 (110 s) | **1,918 passed, 0 failed, 0 skipped**; exit 0 (127 s) |
| `ruff check` / `ruff format --check` | All checks passed (exit 0) / 261 files already formatted (exit 0) | — |

- **Harness growth:** 237 cases became 345, because the two M15 scenarios run every scenario-parametrised harness test and the 106 L-P1 contract tests joined the gate.
- **Environment:** no environmental failures or timeouts occurred.
- **Tree stability:** the source tree was identical before and after the runs.

### 6.4 Historical note (not re-run)

The previous M15 full regression (2026-12-03) was **not entirely green**:
- Python 3.13.3: 4,124 passed, 0 failed, 1 skipped.
- Python 3.11.8: 4,123 passed, **1 failed**, 1 skipped.

The failure was `test_browser_overlay::test_overlay_is_off_by_default_and_charts_page_only`, a 10 s sign-in-form timeout under concurrent load. It passed 3/3 when re-run in isolation, and its file passed 30/30.

An isolated re-run is not a green full regression. No full regression was needed here: no source file changed, and the test changes are covered by the targeted runs and the gate.

---

## 7. Remaining limitations and decisions for you

| # | Decision | Recommendation |
|---|---|---|
| **D-FREEZE** | Accept feature contract v1 (§3) and Phase 2 (Days 7 and 8), and declare the feature freeze | **Approved in principle (2026-12-03), subject to final verification.** Outcome in §8. |
| **D-L1** | How to close L-P1 | **Approved handling recorded (§8):** register status stays `mitigated`, with contract C-CLOSURE-1 to 3 as the documented, gate-enforced resolution. No behaviour change. |
| **D-C2** | Correct the inaccurate `closure.py` comment (I2) before the freeze | **COMPLETED (2026-12-03, §8).** Comment-only. |
| **D-H4** | The H4 role for M15 (§4) | **Option B approved as the future design direction (2026-12-03). NOT implemented.** It needs a separate scoped task, new strategy versions, tests and review. Contract v1 keeps H4 as context only (C-HTF-1). |
| D-DAY7 | Acceptance of the Day 7 card (`T2026-12-06`, COMPLETED) | **Approved, subject to final verification.** Outcome in §8. |

**Carried limitations:**
- L-P1 (availability), L-P2 and L-P4;
- the provisional T0 calendar;
- unvalidated parameters;
- M15 synthetic-only, with its open decisions D1–D10;
- no M15 holding-period assumption;
- the running backend serves the M15 frontend but not the M15 backend (`JOHANNA_M15_IMPLEMENTATION.md` §E.1).

**Not authorised by this task:** historical data acquisition, dataset registration, replay, deployment, shadow operation, trading, and any Phase 3/4 or ML work.

**Safety.**
- Execution remains **DISABLED** and the shadow scheduler remains **OFF**.
- There was no MT5 or broker contact and no orders.
- There was no backend restart or deployment. The backend PID 35416, started by the user at 08:22:19 UTC, was seen only in a read-only process listing.
- No production journal, database or data was accessed.
- No Git commands were run. No unrelated process was stopped.
- Credentials and authentication are unchanged.

---

## 8. Approved finalisation (2026-12-03)

You approved the finalisation sequence. Day 7 and feature contract v1 were approved in principle, **subject to successful final verification**.

### 8.1 Decisions recorded

| Decision | Recorded outcome |
|---|---|
| D-C2 | **COMPLETED.** The `closure.py` comment above `COMPLETION_GRACE` now separates the 60 s grace from T2's tick-age tolerance (−60 s to +120 s, `snapshot.SnapshotLimits`). It also states that `clock_only` affects availability only, because an accepted T4 window needs every candle `tick_observed`. **Comment-only:** the AST is identical before and after, `COMPLETION_GRACE` = 60 s, the T2 limits are −60/+120 s, and classification is unchanged (`logs/closure_comment_only_check.log`). `closure.py` sha256 went from `09edd2a2…721d` to `2fba57ed565f2e790efaa9fe1f384a609760b2146d2ac4821e3193ee0a51d737`. The design doc's line reference (`closure.py:25-39` → `29-43`) was updated to match. |
| D-L1 | **Approved handling:** L-P1 stays `mitigated` in the register and in the gate's `KNOWN_RISKS`. The documented resolution is contract C-CLOSURE-1 to 3 (§3.4), enforced by `tests/test_lp1_closure_contract.py` as a gate module. There is no integrity risk; the remaining effect is availability only. No threshold or behaviour changed. |
| D-H4 | **Option B approved as the intended future direction:** per-strategy informational H4 context, with cautions and no universal veto. **Not implemented.** It needs a separate scoped task with new strategy versions, tests and review. Until then contract v1 keeps H4 as context only (C-HTF-1). |
| D-DAY7, D-FREEZE | Approved, conditional on §8.2. |

### 8.2 Final verification

Run on 2026-12-03 after the D-C2 edit, against the final tree (`p2fin/run_verify.sh` in the evidence package):

| Run | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Feature-freeze gate (harness + Range Reversal event time + L-P1 closure contract) | **345 passed, 0 failed, 0 skipped**; `FEATURE FREEZE (harness criterion): PERMITTED`; exit 0 (168 s) | **345 passed, 0 failed, 0 skipped**; PERMITTED; exit 0 (160 s) |
| 39 targeted modules: the 37 from §6.2 plus `test_live_market` and `test_live_market_remediation` (T1 closure labelling) | **1,976 passed, 0 failed, 0 skipped**; exit 0 (476 s) | **1,976 passed, 0 failed, 0 skipped**; exit 0 (480 s) |
| `ruff check` / `ruff format --check` (src, tests, scripts) | All checks passed (exit 0) / 262 files already formatted (exit 0) | — |
| Comment-only check on `closure.py` | AST identical; grace 60 s; T2 −60/+120 s; exit 0 | — |
| Tree stability (`src`, `tests`, `scripts` hashed before and after the runs) | **Identical** (`TREE_STABLE`) | |

- The targeted set includes the L-P1 contract tests and the closure, snapshot, window, recency, continuity and T1 tests the brief asked for.
- No failures and no timeouts. No re-runs were needed.
- No full regression was run for this step. The only source change is a comment (identical AST).
- The full-regression history in §6.4 still applies: the M15 run had one failure on 3.11.8, a browser timeout.
- The final hashes of the contract modules are in the evidence package (`04_hashes/contract_v1_modules.sha256`).

### 8.2.1 Outcome

Verification passed, so the conditional approvals take effect:

| Item | Status (2026-12-03) |
|---|---|
| Phase 2 Day 7 (`T2026-12-06`) | **ACCEPTED** |
| Phase 2 Day 8 (`T2026-12-07`) | **ACCEPTED** |
| Phase 2 (Market Intelligence) | **ACCEPTED** |
| Feature contract v1 (§3) | **FROZEN.** Any change from now on follows the change control in §3.13: a documented decision and a versioned change. |
| H4 Option B | Approved future direction, **not implemented** |
| L-P1 | `mitigated`, resolved by contract C-CLOSURE-1 to 3 |

### 8.3 Status of other work in the tree

Phase 3 Day 1 (orchestration) was implemented under your earlier brief, before this finalisation brief arrived. It changed `src/johanna/analysis/strategy_interface.py` and `src/johanna/analysis/strategies.py`, added `tests/test_orchestration.py`, and updated documents (`docs/JOHANNA_PHASE3_DAY1_ORCHESTRATION.md`). **Neither source file is a contract v1 module (§3),** and no T1–T6 module changed. The contract module hashes in the evidence package are therefore unaffected. The Phase 3 Day 1 work is **awaiting your review** and was paused when this brief arrived. It is not part of the Phase 2 acceptance.
