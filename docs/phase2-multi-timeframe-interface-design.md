# Phase 2, Day 2 — Multi-timeframe Interface Design

**Status:** DESIGN ONLY, NOT IMPLEMENTED. Nothing in this document exists in the code unless it is marked **[EXISTING]**. Everything marked **[PROPOSED]** is a design for a future authorised task. **[UNRESOLVED]** marks a decision this document does not take.
**Date:** 2026-11-29 (roadmap date: 1 Dec 2026) · **Roadmap:** Phase 2, Day 2 "Multi-timeframe interfaces"
**Input:** the accepted Phase 2 Day 1 audit (`JohannaResearch/audits/JOHANNA_PHASE2_DAY1_T1_T6_FEATURE_AUDIT.md`)
**Execution remains DISABLED.** This design adds no execution path and changes no safeguard.

> **Update 2026-11-29 (Phase 2, Day 3).** The pure HTF layer of §5–§8 is now **IMPLEMENTED (source) and TESTED (offline, synthetic data)** in `src/johanna/analysis/timeframes.py`. See **§16** for what was built, the data-availability matrix and what remains open. It is **not deployed, not active and not empirically validated**. No strategy declares a requirement, so production behaviour is unchanged. Sections 1–15 remain the design of record.

---

## 1. Objective and scope

**Objective:** define one small, temporally safe way for any strategy to read information from a timeframe higher than the one it is evaluated on. The design must satisfy three conditions:

- **No future information:** information from a higher timeframe (HTF) is used only if it was knowable at the decision time;
- **Explicit gaps:** missing, stale, incomplete or invalid HTF data is explicit and fails closed;
- **Per-strategy needs:** each of the four strategies declares its own needs, or declares that it needs none.

**Out of scope:**
- implementation;
- choosing the timeframe combinations or parameters for any strategy;
- changing any T1–T6 calculation, strategy rule, threshold or safeguard;
- empirical validation.

**Why this document is new:**
- No existing document covers multi-timeframe design.
- `docs/JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md:133` states the current position ("Single timeframe: no higher-timeframe confirmation exists, and none is claimed").
- The per-stage designs live in `docs/t1…t6-*.md`.
- TC-I11 in `docs/JOHANNA_TREND_CONTINUATION_IMPROVEMENT_REGISTER.md:28` is only a proposed improvement.

## 2. Existing architecture findings [EXISTING]

| Concern | Implementation | Evidence |
|---|---|---|
| Market data retrieval | One MT5 bars job per (pair, timeframe, count): tick read first, then bars; each read has its own retrieval time | `live_market.py:455-500` (`bars`), `:1391-1416`, `:1418-1430` (`snapshot`) |
| Representation | T2 snapshot: `bars.items[]` with `t` (UTC open), o/h/l/c/v, `spread_points`, `closure`, `complete`, `close_t`, `valid`, `issues`; `tick`; retrieval/serving times; `eligibility` | `snapshot.py:109-160`, `live_market.py:1514-1536` (`_bar`) |
| Timeframes accepted | Live data: M1, M5, M15, M30, H1, H4, D1. Analysis (T5/T6): **H1, H4, D1 only**. Shadow, notifications, cost evidence: H1/H4/D1 | `live_market.py:58`; `analysis/engine.py:41`; `shadow_evaluation.py:85` |
| Candle close | `close = server_clock.bar_close_utc(open, step)`: fixed length of server wall time, converted to UTC; server clock configured `UTC`, shift 0 | `adapters/mt5.py:266-272`; `config.py:43-44` |
| Closure label | `tick_observed` (latest tick ≥ close), else `clock_only` (bars retrieval ≥ close + 60 s), else `forming`; `unknown` for DST gap/fold or archived bars | `analysis/closure.py:29-43`; `live_market.py:476-488, 1457-1461` |
| Freshness | T2 limits: snapshot age ≤ 5 s at `analysed_at`; tick age −60…+120 s "verified"; non-MT5 source refused | `snapshot.py:36-47, 73-106, 200-201` |
| Window | T4: newest 661 closed candles (EMA200 convergence), forming newest candle excluded; 8 dimensions; rejected / provisional / accepted | `window.py:157-625`, `:336-341`; `features.py:113-129` |
| Missing / invalid candles | T1 reports, never drops; T3 classifies gaps (`peers=None` in production, so unexplained gaps are `unknown`); T4 fails closed; T4.1 rejects candles wholly inside a closure | `continuity.py:271-354`; `window.py:107-155, 518-561`; `market_analysis.py:151-154` |
| Evaluation pipeline | One timeframe per evaluation: `_compute` → T4 → T5 → T6 → `evaluate_strategies` → `coordinate` | `market_analysis.py:141-192, 223-230`; `decision.py:717-775` |
| Strategy context | `StrategyContext`: one timeframe; frozen; candles with per-candle ATR; T6 states; levels; confirmed swings; event-time helpers `closed_by`, `atr_at`, `levels_at`, `last_swing_at`, `context_at` | `strategy_context.py:119-143, 342-415, 426-500, 540-610` |
| Strategy status vocabulary | `qualified`, `not_qualified`, `not_applicable` ("the market is not the kind the strategy addresses — not a failure"), `not_evaluable` ("inputs missing or untrusted — not a rejection") | `strategy_contract.py:32-34`; `strategy_interface.py` docstring |
| Coordinator | No usable shared context → `NOT_EVALUABLE`; otherwise only `qualified` results are compared; non-qualified statuses are listed in the reasons. No voting, no strategy priority | `strategy_coordination.py:1-30, 95-200` |
| Dependencies declaration | Free-text `DEPENDENCIES` tuple per strategy (not machine-checkable) | `strategy_trend.py:60-66` etc.; `strategy_interface.py:118, 476` |
| Background reads | Admitted only when the worker is idle and quiet; otherwise refused at once (`BACKGROUND_DEFERRED`), never queued | `live_market.py:93-133` |

**HTF functionality: none exists.** Only the following do, and they are disclosures, not functionality:
- **Limitation notices:** "single timeframe: no higher-timeframe confirmation" in all four strategies and in T6 (`decision.py:69`, `strategy_trend.py:169`, `strategy_breakout.py:418`, `strategy_range.py:77`, `strategy_sweep.py:381`).
- **A diagnostic stub:** `strategy_diagnostics.higher_timeframe()` (`:453-457`), which always reports unavailable.

**How the strategies use timeframe information today.** Each evaluates only its own timeframe's candles, using `ctx.step_seconds`. None reads another timeframe.

## 3. Current timeframe handling: limits relevant to multi-timeframe work [EXISTING]

1. **Timeframe flow.** The timeframe is passed as a string and checked against a module tuple at each layer: API/`analyse` → `LiveMarketService.bars` (`TIMEFRAMES`) → T5 (`SUPPORTED_TIMEFRAMES`). There is no ordering or "higher than" relation anywhere.
2. **D1 has no higher supported timeframe.** W1 is not in `live_market.TIMEFRAMES`.
3. **The window is one size for every timeframe.** 661 closed candles is about 28 calendar days of H1, about 110 of H4 and about 2.6 years of D1 (Day 1 audit §7).
4. **Unconfigured closures reject the window.** The calendar has only two holidays (`sessions.py:66-77`), and production supplies no peers. Any unconfigured closure in the window is therefore `gap_unknown`, and T4 FAILs. **A 2.6-year D1 window is the most exposed to this** [UNRESOLVED: actual D1 acceptance rate is unmeasured].
5. **Partial session candles are not flagged** (Day 1 L-I1).
   - Measured with the existing `continuity.scheduled_open_seconds` under `EXNESS_T0_PROVISIONAL` (fraction of the candle the schedule expects ticks in, excluding rollover and reopen tolerance):

     | Candle | Fraction |
     |---|---|
     | Sunday D1 (US winter) | **0.062** |
     | Sunday D1 (US summer) | **0.104** |
     | Friday D1 | 0.917 |
     | Sunday H4 20:00Z | **0.375** |
     | Friday H4 20:00Z | 0.5 |
     | Christmas Day D1 | 0.0 |
     | Normal weekday D1 | 0.979 |

   - T4.1 rejects only candles wholly inside a closure (fraction 0).

## 4. Proposed interface architecture [PROPOSED]

```
                         one evaluation, one analysed_at
 LiveMarketService ──► base TF snapshot ─► T4 ─► T5 ─► T6 ─► StrategyContext (base, unchanged)
        │                                                          │
        └─► HTF snapshot(s), only those some strategy requires     │
              ─► T4 ─► T5 ─► (T6 features/conditions) ─► TimeframeView ──► HTF alignment
                                                                   │      (pure, §6)
                                                                   ▼
                                          MultiTimeframeContext {base ctx, htf views, alignment}
                                                                   │
                         evaluate_strategies: each strategy reads only the HTF views it declared
                                                                   │
                                          coordinate (unchanged rules; §11 clarifications)
```

**Placement:**
1. **Alignment module.** A new pure module in `johanna.analysis`, for example `analysis/timeframes.py` (name unresolved). It holds the timeframe relation, the alignment and selection functions and the view contracts. It does no I/O, reads no clock and is deterministic, like T3/T4.
2. **Fetch and build.** These happen in `MarketAnalysisService._compute` and the shadow `_attempt`: one extra bars job per *required* HTF on the existing worker, with the same `analysed_at` for every timeframe. Each HTF runs through the **existing, unchanged** T4 → T5 (→ T6 features/conditions) path.
3. **Strategy access.** Strategies receive HTF information only through the frozen context, as an additive field. The base `StrategyContext` and all current behaviour stay unchanged while no strategy declares an HTF requirement.

**Why not extend the existing contracts in place:**
- `StrategyContext` is single-timeframe by construction: `step_seconds`, candles, levels and states all refer to one timeframe.
- Merging a second timeframe into its fields would make every existing consumer ambiguous.
- A separate per-timeframe view keeps the base context, its `context_id` semantics and all existing tests intact.
- The T2 snapshot, T4 validation and T5 analysis objects are **reused as-is** inside the view. No new candle or indicator model is introduced.

## 5. Proposed interface contracts [PROPOSED; illustrative types, not implemented]

### 5.1 `TimeframeRelation`: which timeframe is higher

```python
# PROPOSED
TIMEFRAME_ORDER = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")      # from live_market.TIMEFRAMES
def is_higher(htf: str, base: str) -> bool                           # strict order
def nests(htf: str, base: str, server_clock) -> bool                 # every base candle lies in
                                                                     # exactly one HTF candle
```

- **Purpose:** an explicit, validated relation. There is none today (§3.1).
- **Validation:**
  - unknown timeframe → error;
  - `htf` not strictly higher → error;
  - nesting is checked, not assumed: H1⊂H4⊂D1 nest on a UTC server clock with D1 opening 00:00 UTC (`window.py` `D1_CONVENTION`, status "observed").
- **[UNRESOLVED]:** nesting under a DST-observing or shifted server clock must be proven before any non-UTC configuration is supported. Until then, `nests` fails closed when `server_clock.is_utc` is false.

### 5.2 `TimeframeRequirement`: declared by each strategy, per base timeframe

```python
# PROPOSED -- one per (strategy, base timeframe, higher timeframe); absence = not requested
@dataclass(frozen=True)
class TimeframeRequirement:
    base: str  # e.g. "H1"
    timeframe: str  # e.g. "H4"   [UNRESOLVED: actual combinations]
    role: str  # "gate" (a failed/unavailable HTF blocks qualification)
    # | "context" (recorded, may add a caution, never decides)
    needs: tuple[str, ...]  # named views, e.g. ("conditions.trend_regime", "levels")
    max_lag_candles: int = 0  # HTF candles the selected one may lag the expected one by
    allow_partial_session: bool = False  # see §9
```

- **Purpose:** a machine-checkable replacement, *for timeframes only*, of the free-text `DEPENDENCIES`. The free-text tuple stays.
- **Declared with:** the strategy module, next to `PARAMETER_SET`, and recorded in the registry. It becomes part of the strategy's `parameter_fingerprint`, so a change of requirement is a versioned change.
- **Validation (at registry build; fail closed at import):**
  - `is_higher`;
  - `nests`;
  - `role` in the allowed set;
  - `needs` in the published view names.
- **Default:** no requirement for any strategy. **The current behaviour is the zero-requirement case.**

### 5.3 `TimeframeView`: one validated timeframe as of the decision time

```python
# PROPOSED
@dataclass(frozen=True)
class TimeframeView:
    timeframe: str
    status: str  # "available" | "unavailable"           (no third "degraded" state)
    reasons: tuple[str, ...]  # existing T2/T4/T5 codes + alignment codes (§8)
    snapshot_ref: Mapping  # snapshot_id, retrieved times, eligibility (existing T2 fields)
    validation: Mapping  # the existing T4 result object (verdict, dimensions, window.candles)
    analysis: Mapping | None  # the existing T5 result; None when T4 rejected
    market: Mapping | None  # existing T6 features + conditions for this TF (optional, §5.5)
    alignment: Mapping  # §6: decision_time, selected_close, expected_close, lag, as_of
    session: Mapping  # §9: per-candle scheduled-open fractions, partial flags
```

- **Required fields:** `timeframe`, `status`, `reasons`, `snapshot_ref`, `validation`, `alignment`, `session`.
- **Optional:** `analysis` and `market`. These are present only when `status == "available"` and the view is requested.
- **Timestamp semantics:**
  - all instants are UTC (`Z`);
  - candles keep the T1 convention (`t` = open, `close_t` = `bar_close_utc`);
  - `alignment.as_of` is the **close** of the selected (newest usable) HTF candle, the same meaning as T6 `as_of_utc` (`features.py:375`).

### 5.4 `MultiTimeframeContext`: the frozen container strategies read

```python
# PROPOSED -- additive; the base StrategyContext is unchanged
@dataclass(frozen=True)
class MultiTimeframeContext:
    base: StrategyContext  # existing, unchanged
    decision_time: datetime  # = base as_of (close of the base candle)
    views: Mapping[str, TimeframeView]  # only timeframes some strategy requires
    requested: Mapping[str, tuple[str, ...]]  # strategy_id -> timeframes it declared
```

- **Construction:** built **once per evaluation** with the same `FrozenMap` deep-freeze as `StrategyContext` (`strategy_context.py:41-60`).
- **Identity:** `context_id` and `context_integrity` are extended to cover every view's market content, with `RUNTIME_PROVENANCE_FIELDS` excluded as today. Two evaluations with identical base and HTF content get the same id.
- **Consumers:** `evaluate_strategies` hands each strategy the base context plus only the views it declared. A strategy cannot read an undeclared view (enforced by the accessor, §5.5).

### 5.5 Accessor functions: the only way a strategy reads HTF data

```python
# PROPOSED -- pure; each returns a value or an explicit Unavailable(reason_codes)
htf_state(mctx, strategy_id, tf, name)  # e.g. "trend_regime" as of decision_time
htf_levels_at(mctx, strategy_id, tf, side, moment)  # levels as they stood at `moment` (D-2)
htf_last_swing_at(mctx, strategy_id, tf, kind, moment)
htf_closed_by(mctx, strategy_id, tf, moment)  # HTF candles closed at or before `moment`
```

- **Rule:** every accessor that takes a `moment` applies the existing event-time reconstruction on the HTF view (`closed_by` / `atr_at` / `levels_at` semantics, `strategy_context.py:426-500`).
- **`moment` constraint:** it must be ≤ `decision_time`. A later moment raises a contract error.
- **No raw cluster access:** there is deliberately no accessor that returns a timeframe's raw T5 clusters. That closes L-P4 for HTF data.
- **Undeclared access:** reading an undeclared timeframe or need returns `Unavailable(("htf_not_declared",))`, and the strategy contract's validation treats that as a contract violation. No silent value is ever returned.

**How the six concepts in the brief map:**

| Concept | Contract |
|---|---|
| (1) timeframe snapshot | Existing T2 snapshot inside `TimeframeView` |
| (2) multi-timeframe context | `MultiTimeframeContext` |
| (3) candle availability and completeness | `TimeframeView.validation` (existing T4) plus `alignment` and `session` |
| (4) feature validity | Existing T5/T6 component statuses inside the view, plus accessors returning `Unavailable` |
| (5) alignment and freshness metadata | `TimeframeView.alignment` |
| (6) strategy requirements | `TimeframeRequirement` |

## 6. Timestamp and candle-alignment rules [PROPOSED] (AC1)

| # | Rule |
|---|---|
| A1 | **One clock per evaluation.** Every timeframe's snapshot is judged at the same `analysed_at` (read after the last snapshot returns), and T2 freshness applies to each snapshot with its existing limits (`snapshot.py:36-47`) |
| A2 | **UTC only.** All instants are timezone-aware UTC; server time is converted only through `ServerClock` (`adapters/mt5.py`). A naive or non-UTC instant is an `htf_alignment_invalid` error |
| A3 | **Candle identity.** Open `t`; close `= server_clock.bar_close_utc(t, step)`. No other close computation is allowed |
| A4 | **Decision time.** `D` = the base view's `as_of` = close of the newest closed base candle (existing T6 semantics, `tests/test_p51_as_of.py:37-45`) |
| A5 | **Eligible HTF candles.** An HTF candle `h` is usable at `D` only if **`close(h) ≤ D`** *and* it is inside the HTF view's T4-accepted window. The HTF candle containing `D` (open ≤ D < close) is **never** usable, whatever its closure label |
| A6 | **Selected HTF candle.** `selected` = the newest eligible HTF candle. `as_of(view) = close(selected)` |
| A7 | **Expected HTF candle.** `expected` = the newest HTF slot with `close ≤ D` that the session calendar schedules as open (via the existing `slot_required`/`closures_overlapping` logic) |
| A8 | **Lag check.** `lag = number of required HTF slots between selected and expected`. `lag > requirement.max_lag_candles` (default 0) → `htf_stale` → view unavailable for that requirement. An older candle is never silently substituted |
| A9 | **Coinciding closes.** When `close(expected) == D` (for example H1 12:00 and H4 12:00), `expected` is usable only if its closure is evidenced in the HTF snapshot (A10). If the HTF snapshot still shows it forming, the view is `htf_stale` (lag 1), not "use the previous H4" |
| A10 | **Closure evidence.** The selected HTF candle and every HTF window candle must be `tick_observed`; this is the existing T4 rule that `clock_only`/`unknown` make the window provisional. **An HTF view is `available` only when its T4 verdict is `accepted`**, so a provisional HTF window is unavailable, never "diagnostic input" to a gate |
| A11 | **Nesting.** Each base candle used together with an HTF value must lie inside exactly one HTF candle (`open(h) ≤ open(b)` and `close(b) ≤ close(h)`); a violation is `htf_alignment_invalid` |
| A12 | **No later information.** HTF features at `D` are computed from the HTF window **ending at `selected`**. In live operation that is the normal T4 window. In historical (replay) use, the HTF candles closed after `D` are removed *before* T4/T5 run (the `context_at` principle), never by filtering a later computation |

**Clock tolerance and grace (L-P1):**
- Rules A5 and A10 make the HTF side independent of the `clock_only` path. A partial HTF candle mislabelled `clock_only` makes the HTF window provisional, so the view is unavailable.
- The base-timeframe mismatch (60 s grace against the 120 s verified tick age) **remains unresolved** and is not widened by this design.
- **Before implementation:** add a clock-skew test for skew between 60 and 120 s (Day 1 recommendation 6).

## 7. Candle completion and freshness rules [PROPOSED] (AC1)

| Condition | Representation | Source of truth |
|---|---|---|
| Closed, evidenced | Candle `closure == "tick_observed"`, `complete == true` | T1 [EXISTING] |
| Closed by clock only | `clock_only` → HTF window provisional → view `unavailable`, reason `clock_only_closure` | T1/T4 [EXISTING codes] |
| Open (forming) | Excluded by T4 when newest; FAIL when inside the window; never eligible under A5 | T4 [EXISTING] plus A5 |
| Fresh | T2 `eligibility == live` at `analysed_at`, and `lag == 0` | T2 [EXISTING] plus A8 |
| Stale snapshot | T2 `snapshot_stale` / `clock_unverified` etc. → T4 snapshot dimension → view unavailable | T2/T4 [EXISTING] |
| Delayed (lagging) HTF | `lag > max_lag_candles` → `htf_stale` | A8 [PROPOSED code] |
| Missing candles | T3 gaps → `gap_unknown` / `gap_symbol_missing` FAIL; E1 `closed_history_gap` | T3/T4/E1 [EXISTING] |
| Insufficient history | T4 `insufficient_history` / `insufficient_warmup` FAIL; T5 `insufficient_history` / `not_converged` | [EXISTING] |
| Invalid or inconsistent timestamps | T4 `invalid_timestamps` / `out_of_order` / `conflicting_duplicates`; E1 `candle_after_reference`; A2/A11 `htf_alignment_invalid` | [EXISTING] plus [PROPOSED] |

**Every non-`available` view carries all of its reason codes.** A strategy or coordinator can always say *why*.

## 8. Missing and invalid higher-timeframe data [PROPOSED] (AC2)

**New reason codes only, no new statuses.** Four alignment codes are added to the existing reason vocabulary:
- `htf_stale`
- `htf_alignment_invalid`
- `htf_not_declared`
- `htf_unavailable`

The last of these is the strategy-level wrapper code, `<prefix>_htf_unavailable`, following existing prefixes such as `rr_input_unavailable`.

**The existing statuses keep their meaning:**
- the strategy statuses `qualified` / `not_qualified` / `not_applicable` / `not_evaluable`;
- the T6 outcomes `NO_TRADE` / `MARKET_CONDITION` / `TRADE_CANDIDATE`;
- the coordinator states.

| Situation | HTF view | Strategy with `role="gate"` | Strategy with `role="context"` | Strategy without requirement |
|---|---|---|---|---|
| HTF not declared for this strategy / base TF | not built for it | — | — | evaluates exactly as today |
| No HTF history at all | `unavailable` (`insufficient_history`) | **`not_evaluable`**, `<p>_htf_unavailable` + view reasons | evaluates on base; records `htf_context_unavailable` caution; HTF never contributes | unchanged |
| Insufficient history / not converged | `unavailable` (T4/T5 codes) | `not_evaluable` | as above | unchanged |
| Missing HTF candles (gap) | `unavailable` (`gap_unknown` …) | `not_evaluable` | as above | unchanged |
| Stale or lagging | `unavailable` (`snapshot_*`, `htf_stale`) | `not_evaluable` | as above | unchanged |
| Incomplete (forming / clock-only) | not eligible (A5) or `unavailable` (A10) | `not_evaluable` | as above | unchanged |
| Invalid data / conflicting timestamps | `unavailable` (T4 codes, `htf_alignment_invalid`) | `not_evaluable` | as above | unchanged |
| HTF available, and its information contradicts the setup | `available` | the strategy's **own rule** decides (`not_qualified` or a veto): a valid market rejection | caution only | unchanged |
| HTF fetch deferred (background contention) | `unavailable` (`background_deferred`) | `not_evaluable` (the shadow scheduler's existing retry/skip handles it) | as above | unchanged |

**Binding rules:**
- **M1, no implied direction.** An unavailable view never yields a state value: there is no default "neutral", "bullish" or "bearish". Accessors return `Unavailable`.
- **M2, `not_applicable` is applicability only.** It remains reserved for "the market is not the kind the strategy addresses". **Missing HTF data can never produce `not_applicable`.** A timeframe that a strategy does not need is expressed by the *absence of a requirement*, not by a status.
- **M3, no degraded gate.** There is no "degraded" evaluation for a gate requirement. Either the required HTF view is `available` or the strategy is `not_evaluable`. A context-role requirement can never turn a result into `qualified` and never blocks one.
- **M4, Trend Continuation through T6.** TC runs inside T6's decision table. A gate HTF input for TC that is unavailable maps to the **existing R5** ("required setup input unavailable" → `NO_TRADE`, `decision.py:584-592`), with input `htf:<TF>:<need>`. It never maps to R6/R7.
- **M5, base context first.** If the base context is unavailable (T6 R1/R2), behaviour is unchanged: everything is `not_evaluable`, and the coordinator is `NOT_EVALUABLE`. HTF is not fetched or used.

## 9. Sunday and partial-candle handling [PROPOSED; treatment UNRESOLVED]

**Per-candle annotation.** Every view gets one more piece of information, `session.fraction[t]`. It is computed with the existing `continuity.scheduled_open_seconds(t, close_t, config) / step`, over closures **without** rollover, so a normal day is 1.0 [PROPOSED variant; the existing function subtracts rollover]. `partial = fraction < 1`.

**Rule, independent of the treatment decision:**
- An HTF candle with `partial == true` may be the selected candle (A6) only if the requirement sets `allow_partial_session = True`. The default is `False`.
- Otherwise the view is `unavailable` with reason `htf_partial_session`. An earlier full candle is **not** silently substituted (A8 applies).
- The effect: H1 → D1 confirmation is unavailable on the Sunday evening and Monday-before-close hours whenever the selected D1 is Sunday's 6% candle. That is deliberate (fail closed) and must be measured before any strategy adopts D1.

**Indicator inputs [UNRESOLVED, a behaviour decision that changes T5 values].** Partial candles currently enter EMA/ATR/ADX as normal candles on every timeframe, base included. The options are:
- (a) annotate only (no change);
- (b) exclude partial candles from HTF indicator inputs;
- (c) merge Sunday D1 into Monday, or use a broker-session D1.

This design requires only the annotation. The 4 Dec "daily history review" task should quantify the effect first.

**Broker sessions:**
- The schedule is `EXNESS_T0_PROVISIONAL`. Its D1 convention is "observed", and its holiday list is incomplete.
- Irregular candle durations, such as a broker shortening a session, cannot be detected from bars alone. `fraction` reflects the *configured* schedule only.
- **[UNRESOLVED]:** confirmation of the broker session calendar, and the treatment of unconfigured holidays (they currently become `gap_unknown` and rejected windows).

## 10. Strategy-by-strategy compatibility (AC3)

**Common to all four.** The repository establishes **no** HTF requirement for any strategy. Every timeframe pairing below is **[UNRESOLVED]**; TC-I11's "H1+H4, H4+D1" is a proposal only. A D1 base has no supported HTF, so a D1-base requirement cannot be declared until W1 support is decided [UNRESOLVED].

### 10.1 Trend Continuation

| Area | Required design detail |
|---|---|
| Relevant timeframes | Base H1/H4/D1 (existing). HTF candidate pairings H1→H4, H4→D1 (TC-I11, **unresolved**) |
| Required information | HTF `conditions.trend_regime`, `conditions.directional_bias` and possibly HTF EMA alignment, as of `D`. **Not** `require_ema200_alignment`, which is a no-op (U-1); an HTF EMA rule needs its own effective, tested parameter |
| Alignment rules | A4–A10: HTF states of the newest HTF candle with `close ≤ D`, T4-accepted, tick-observed, lag 0 |
| Missing data | `gate` → T6 R5 `NO_TRADE` / `not_evaluable` (M4); `context` → caution only |
| Incomplete data | Forming or clock-only HTF candle never used (A5/A10) → unavailable |
| Failure conditions | Base R1/R2 (unchanged); HTF view unavailable for a gate; HTF partial-session selected without `allow_partial_session` |
| Interface requirements | `TimeframeRequirement`, `MultiTimeframeContext`, `htf_state`. Base-TF entries remain independent of HTF unless a gate is declared |
| Notes | `trend_strength` and `momentum` are caution-only today (U-3). An HTF version must declare `role` explicitly; it must not silently become a gate |

### 10.2 Breakout and Retest

| Area | Required design detail |
|---|---|
| Relevant timeframes | Base H1/H4/D1; HTF levels possibly H4/D1 (**unresolved**) |
| Required information | HTF support/resistance **as they stood at the break and retest event times**; HTF ATR at those times; possibly HTF regime as context (its base regime is already "context only", RQ-BR-5) |
| Alignment rules | `htf_levels_at(..., moment=event_time)` with `event_time ≤ D`; only HTF pivots with `confirmed_at ≤ event_time` and HTF ATR known at `event_time` (D-2 semantics extended to HTF; L-P4) |
| Missing data | Gate → `not_evaluable` (`br_htf_unavailable`); context → caution |
| Incomplete data | HTF candle containing the event, or containing `D`, never contributes (A5); `levels_at` uses only HTF candles closed by `moment` |
| Failure conditions | Any `moment > D` (contract error); HTF reconstruction returns `None` (unknown ATR or invalid pivot) → `not_evaluable` |
| Interface requirements | `htf_levels_at`, `htf_closed_by`; `MultiTimeframeContext` |
| Prefix safety | Required: an extension of `test_d4_prefix_invariance` to HTF views (appending later HTF and base candles must not change the result at `D`) |

### 10.3 Range Reversal

| Area | Required design detail |
|---|---|
| Relevant timeframes | Base H1/H4/D1; HTF range context possibly H4/D1 (**unresolved**) |
| Required information | HTF regime (`ranging`?) and HTF boundaries **at the reaction candle's close** (for "reaction at boundary") and at `D` (for "confirmation" and selected level) |
| Alignment rules | Reaction checks use `htf_levels_at(moment=close(reaction))`; the range-broken lookback uses `htf_levels_at(moment=close(candle_j))` per candle; the selected level uses `moment = D` |
| Missing data | Gate → `not_evaluable` (`rr_htf_unavailable`); context → caution |
| Incomplete data | as above (A5/A10) |
| Failure conditions | as above, plus HTF regime unavailable when declared |
| Interface requirements | `htf_state`, `htf_levels_at` |
| **L-P3** | The interface **provides event-time HTF levels only** and has no accessor for raw clusters, so the HTF side cannot repeat L-P3. **The base-TF L-P3 behaviour (`strategy_range.py:101-115, 188, 205-207` using `ctx.levels`) is unchanged and remains UNRESOLVED.** Fixing it is a strategy behaviour change (version bump plus regression) for a separately authorised task. Until it is decided, the Range design should not mix event-time HTF levels with decision-time base levels in one rule without stating the asymmetry in its evidence. **[Historical (Day 2, 2026-11-29). Since corrected: Range Reversal v2 (2026-12-01) reconstructs its base-TF boundaries at the reaction candle's close with `levels_at` (§18.12, §18.13); the line numbers cited refer to v1. L-P3 is `corrected_pending_review`, not resolved, pending independent review.]** |

### 10.4 Liquidity Sweep and Reversal

| Area | Required design detail |
|---|---|
| Relevant timeframes | Base H1/H4/D1; HTF liquidity (equal-extreme clusters) possibly H4/D1 (**unresolved**) |
| Required information | HTF reference clusters and last swing **as known at the sweep window open** (mirrors `strategy_sweep.py`'s base use of `levels_at` / `last_swing_at`) |
| Alignment rules | `htf_levels_at` / `htf_last_swing_at` at `moment = window_open ≤ D`; the reclaim/acceptance trigger stays on base candles that lie inside closed or forming HTF candles. The trigger never needs the HTF candle to have closed, but no HTF *value* from an unclosed HTF candle is used (A5) |
| Missing data | Gate → `not_evaluable` (`ls_htf_unavailable`); context → caution |
| Incomplete data | as above |
| Failure conditions | as above; `moment > D` is a contract error |
| Interface requirements | `htf_levels_at`, `htf_last_swing_at`, `htf_closed_by` |

**Different timeframe sets.** Each strategy may declare different HTFs, or none. The context builds the union of declared views once; nothing forces a common combination.

## 11. Coordinator integration [PROPOSED clarifications]

1. **Unchanged:**
   - the coordinator reads results;
   - it never votes and never uses strategy identity as priority;
   - it never alters a result (`strategy_coordination.py:1-30`).
2. **`not_evaluable` is not a rejection.** It is already listed rather than counted. The clarification proposed: when **every** strategy is `not_evaluable` (for HTF or other reasons) and the base context is available, the coordinator reports `NOT_EVALUABLE` with the per-strategy reasons, not `NO_CANDIDATE`. Today the base-context case alone gives `NOT_EVALUABLE`. [Behaviour change, small, for the implementation task.]
3. **Context differences between strategies are surfaced, not resolved.** A qualified candidate from a strategy with a gate HTF requirement and one from a strategy without it are compared by the existing rules. The assessment records each candidate's `htf_requirements` and view status, so a reviewer sees the difference. No HTF-based preference is introduced.
4. **A gate is the strategy's alone.** The coordinator never fails or vetoes a candidate because *another* strategy's HTF view was unavailable.
5. **Phase 4 is unchanged** and remains the sole risk authority.

## 12. Lookahead and temporal-integrity safeguards (Day 1 findings)

| Finding | Affects the interface? | Protection required | Underlying issue | Investigation before implementation |
|---|---|---|---|---|
| **L-P1** grace 60 s vs tick-age tolerance 120 s | Yes, if HTF accepted `clock_only` | A5 (`close ≤ D`) plus A10 (HTF view available only on T4 `accepted`, which excludes `clock_only`) | **Unresolved** on the base TF (mitigated by R2) | Yes: clock-skew test for skew between 60 and 120 s; measure production skew (needs authorisation) |
| **L-P2** EMA/Wilder window-start dependence | Yes: HTF values must be reproducible | A12 (window ends at `selected`); the view records `validation.window.candles[0]` as its window start; HTF history must satisfy the same 661-candle convergence | **Unresolved** (no T5/T6 prefix harness) | Yes: the 6 Dec prefix-invariance harness should cover HTF views before any HTF gate is enabled |
| **L-P3** Range decision-time levels | Yes, for HTF levels | Event-time-only HTF accessors (§5.5, §10.3) | **Unresolved** on the base TF (strategy change) **[historical, 2026-11-29; corrected in Range Reversal v2, §18.12–§18.13; `corrected_pending_review`]** | Decision needed (Day 1 recommendation 4) **[taken 2026-12-01: event-time boundaries]** |
| **L-P4** S/R clusters with latest ATR | Yes | No raw-cluster accessor; `htf_levels_at` reconstructs with HTF ATR known at `moment` | Remains latent in T5 by design | No, the design avoids it; tests are required at implementation |

**Feature and data-quality findings (none changed by this design):**
- **`require_ema200_alignment` (U-1):** must not be reused for HTF EMA logic. Any HTF EMA rule needs its own parameter, proven effective by a test.
- **`location` (U-2):** no HTF location view is proposed (no consumer).
- **Caution-only dimensions (U-3):** an HTF use must declare `role`; "context" keeps them caution-only.
- **ATR/EMA recomputation (D-1/D-2):** each timeframe's pipeline runs **once** per evaluation and is shared through the view. The design adds no further recomputation of a timeframe already computed. Any per-candle HTF ATR reuses the same `atr_series` path as the base context.
- **Peers=None (D-4):** HTF continuity has the same limitation, and D1 windows (2.6 years) are the most exposed. HTF availability therefore depends on the 3 Dec peer-continuity task and on the session calendar.
- **Sunday partial candles (L-I1):** §9 annotation and default exclusion as the selected candle. Indicator treatment unresolved.

## 13. Unresolved decisions and dependencies

1. Which strategies use HTF at all, with which pairings, and in which role (gate/context). Nothing is established in the repository.
2. W1 support, needed for any D1-base HTF.
3. Treatment of partial session candles in indicator inputs (§9 a/b/c) and the `allow_partial_session` defaults.
4. `max_lag_candles` defaults (proposed 0).
5. Whether HTF windows keep 661 candles. At D1 this needs about 2.6 years and is most exposed to unconfigured holidays. A shorter HTF window would change EMA200 availability, which is a parameter decision.
6. HTF fetch cost and contention: one extra MT5 bars job per required HTF per evaluation (request path and shadow); acceptable latency and contention limits (P6.1).
7. Peer-aware continuity (3 Dec) and calendar completeness, which decide realistic HTF availability.
8. Non-UTC server clocks (`nests` fails closed until proven).
9. Base-TF L-P1 and L-P3 decisions (Day 1). **[2026-12-02: L-P3 decided and corrected in Range Reversal v2 (§18.12–§18.13), pending independent review; the L-P1 decision is still open.]**
10. Coordinator clarification §11.2 (small behaviour change).
11. Journal and evidence: whether HTF view identities, alignment and reason codes are journaled, which affects the decision fingerprint and needs a separate decision; and whether the activation evidence (Day 6) must include gate HTF views.

## 14. Implementation boundaries for a future authorised task

The scheduled 2 Dec task, "Implement higher-timeframe context where historical data permits", depends on approval DATA. In order:

1. **Pure layer first.** Add `TimeframeRelation`, the alignment and selection functions (A1–A12), the session fraction, the view containers and the accessors, with unit and property tests (no I/O). No strategy declares a requirement, so production behaviour is byte-identical, and that is verifiable with the existing regression suite.
2. **Fetch and build behind the zero-requirement default.** The HTF fetch happens only when some declared requirement exists, so with none declared there are no extra MT5 reads.
3. **Tests that must exist before any requirement is declared:**
   - A5/A9 coinciding-close cases;
   - lag and stale cases;
   - partial-session cases;
   - an HTF prefix-invariance extension of `test_d4_prefix_invariance`;
   - "missing HTF never yields a direction" (M1);
   - `not_applicable` never produced by missing data (M2);
   - an R5 mapping test for TC (M4).
4. **Declaring a requirement for a strategy:** each is a strategy version bump, with a parameter-fingerprint change, a regression and a documented decision.
5. **Not part of any of these steps:**
   - changes to T1–T6 calculations;
   - the base-TF L-P1/L-P3 fixes;
   - partial-candle indicator treatment;
   - journal schema changes.

   Each needs its own authorisation.

## 15. Acceptance-criteria assessment (for review; not accepted by this document)

| Criterion | Assessment | Evidence |
|---|---|---|
| **AC1** Timeframe alignment rules defined | Met in design | §6 A1–A12 (UTC, open/close semantics, decision time, eligible and selected HTF candle, lag, coinciding closes, nesting, historical truncation); §7 completion and freshness table; L-P1 handling §6 and §12 |
| **AC2** Interfaces handle missing HTF data | Met in design | §8 situation table, M1–M5, reason codes without new statuses; `not_applicable` vs `not_evaluable` vs `NO_TRADE` separated (M2, M4); coordinator §11 |
| **AC3** Design checked against all four strategies | Met in design | §10.1–10.4 tables; per-strategy unresolved timeframe decisions; L-P3 treatment §10.3 |

**This is a design.** It establishes neither implementation correctness nor any strategy's empirical validity. Empirical validation is recorded separately.

---

## 16. Implementation record — Phase 2, Day 3 (2026-11-29)

**States, kept distinct:**
- **IMPLEMENTED (source):** yes, the pure layer.
- **TESTED (offline):** yes, synthetic data only.
- **Empirically validated:** no.
- **DEPLOYED:** no (the running backend predates Phase 1).
- **OPERATIONAL / ACTIVE:** no. No strategy declares a requirement, and no HTF data is fetched anywhere.

### 16.1 Historical data availability (established 2026-11-29 from authorised sources only)

**Sources inspected:**
- `docs/JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md` (20 Nov; production archive read under that day's approval; **not re-read**, because `data/` is protected);
- `docs/JOHANNA_EXNESS_EURUSDC_H1_SAMPLE_INSPECTION.md`;
- `JohannaResearch/history/reports/*` (inspection JSON, acceptance decision);
- `JohannaResearch/history/converted/EURUSDc/` (listing only);
- the repository-root export `EURUSDc_H1_201601030000_202611202100.csv` (file metadata only);
- `tests/fixtures/l1_live_2026-11-16/` (3 captured envelopes; summaries and 5-candle pullback windows only, no full HTF windows).

**Not inspected:** MT5 (no connection authorised) and the current `data/` archive (protected).

| Instrument | Base timeframe | Candidate higher timeframe | Available history | Usable closed bars | Status |
|---|---|---|---|---|---|
| EURUSDc | H1 | H4 | H1: user export of 60,909 rows (2016-01-03 → 2026-11-20; true H1 from 2017-03-01), inspector verdict REJECTED raw, Baseline v1 "accepted with explicit exclusions" (recommendation; converted, **not registered**). **No H4 export or archive.** Resampling H1 → H4 is excluded by the coverage report | H4: 0 | **Missing (H4)** |
| EURUSDc | H1 | D1 | as above; **no D1 data** | D1: 0 | **Missing (D1)** |
| EURUSDc | H4 | D1 | no H4, no D1 | 0 | **Missing** |
| EURUSDc | D1 | — (W1 unsupported) | — | — | **Not applicable** (no supported HTF) |
| GBPUSDc | H1 / H4 | H4 / D1 | none found in any authorised source | 0 | **Missing** |
| USDJPYc | H1 / H4 | H4 / D1 | none found in any authorised source | 0 | **Missing** |
| GBPUSDc, USDJPYc | D1 | — | — | — | **Not applicable** |
| All | all | all | live MT5 depth (cent symbols) | unknown | **Cannot be inspected** under this authorisation (MT5 contact not authorised) |
| All | all | all | current production archive (`data/`) | unknown since 20 Nov (then: EURUSD H1 only, 83 bars) | **Cannot be inspected** (protected) |

**Consequence:** no instrument/timeframe combination has authorised, usable HTF history today. The capability is therefore implemented and tested on **synthetic** data only (`tests/htf_fixtures.py`). Applying it to real history needs approvals DATA and D11 and HTF exports.

### 16.2 Implemented (source locations in `src/johanna/analysis/timeframes.py`)

| Contract (design §) | Implementation |
|---|---|
| 5.1 relation | `is_higher`, `nests` (UTC server clock only; any other clock is not nested, so it fails closed), `check_relation` (H1/H4/D1 only, strictly higher, nested), `TimeframeRelationError` |
| 5.2 requirement | `TimeframeRequirement` (frozen; `role` gate/context; `needs` from `NEEDS`, **no `location`**; `max_lag_candles` **required, no default**; `allow_partial_session=False`), `validate_requirements` |
| 5.3 view | `TimeframeView` (frozen, `FrozenMap` fields) built by `build_timeframe_view`. It runs the **existing** `evaluate_market_snapshot_with_validation` and `build_context` once. `required_count` is **required (no default)**. `status` is available or unavailable, with explicit `reasons` |
| 5.4 context | `MultiTimeframeContext`, `build_multi_timeframe_context` (one decision time = base close; one `analysed_at`; same base timeframe; no duplicates), `multi_timeframe_context_id` |
| 5.5 accessors | `htf_state`, `htf_levels_at`, `htf_last_swing_at`, `htf_closed_by`. Each returns a value or `Unavailable(reasons)`; a `moment` after `D` is a `TimeframeContractError`; there is **no raw-cluster accessor** |
| §8 gate/context | `check_requirements` → `RequirementCheck(blocking, cautions)` |
| A12 historical | `historical_snapshot`: a T2 snapshot of a read just after `D` holding only candles closed by `D` (same construction as `replay.runner.replay_snapshot`) |

**Integration points (all additive, inert while nothing is declared):**
- `strategy_trend.py` / `strategy_breakout.py` / `strategy_range.py` / `strategy_sweep.py`: `TIMEFRAME_REQUIREMENTS: tuple = ()`. **All four are empty.**
- `strategy_interface.py`:
  - `EvaluationInputs.mtf` (default `None`);
  - `StrategySpec.timeframe_requirements` (default `()`);
  - `_requirements` (validates; **refuses a trend-continuation gate** because the T6 R5 mapping of design M4 is not built);
  - `_evaluate_with_requirements` (M1–M5);
  - `describe_registry()["timeframe_requirements"]`;
  - parameter fingerprint extended **only** when requirements exist, so the empty case leaves every existing fingerprint unchanged.
- `strategies.evaluate_strategies(..., mtf=None)`: passes the context through.

**No change to:**
- any T1–T6 calculation or threshold;
- strategy rules or parameters;
- the coordinator;
- Phase 4;
- the journal;
- `market_analysis` and the shadow scheduler (neither fetches HTF data).

### 16.3 Rules as implemented

**Alignment:**
- **A1:** one `analysed_at` is required for every view (checked).
- **A2:** naive instants raise.
- **A3/A11:** HTF opens must lie on the UTC grid. T4 already refuses off-grid timestamps, and the grid check is a second line.
- **A4:** `D` must be a base-candle close.
- **A5/A12:** a window holding any candle that closes after `D` is unavailable (`htf_alignment_invalid`), never filtered.
- **A6:** the selected candle is the newest window candle.
- **A7:** the expected candle is the newest slot closing by `D` that the calendar requires (`continuity.slot_required`, configured closures).
- **A8:** lag is counted in required slots, and is checked against `max_lag_candles` by the accessors (`htf_stale`).
- **A9:** a forming expected candle is excluded by T4 and refused by E1 recency (`forming_candle_behind_tick` / `closed_history_gap`), so the view is unavailable. The older candle is never used.
- **A10:** the view is available only when T4 is `accepted`, and every window candle is `tick_observed` (explicitly re-checked).

**Missing data:**
- **M1:** `undetermined` and the swing `unavailable` state are `Unavailable(htf_state_undetermined)`. `Unavailable` is falsy and never equals a direction, `neutral`, 0 or `None`.
- **M2:** missing data never produces `not_applicable`.
- **M3:** gate unavailable → `not_evaluable` with `<prefix>htf_unavailable` (for example `br_htf_unavailable`); context unavailable → base result unchanged, plus `htf_context_unavailable: …`.
- **M4:** a TC gate is refused at registry build.
- **M5:** an unavailable base context keeps the strategy's own handling, and `build_multi_timeframe_context` refuses it.

**Session (§9):** every view records per-candle scheduled-open fractions (configured closures, no rollover) and the partial candles. A partial *selected* candle is `htf_partial_session` unless the requirement allows it. Indicator inputs are unchanged.

### 16.4 Tests

`tests/test_htf_context.py` (72 cases) with `tests/htf_fixtures.py`: calendar-aware synthetic candles whose prices depend only on their open time.

| Group | Covers |
|---|---|
| A, relations | valid H1→H4/D1 and H4→D1; equal, lower, unknown and T5-unsupported relations; W1; non-UTC clock; invalid requirements; no lag default; duplicates |
| B, closed bars | closed candle at a coinciding close used; containing candle never used; future-inclusive window refused; truncation before analysis; `clock_only` and forming inside refused; forming expected candle not replaced; lag rule; Sunday partial D1 refused unless allowed; weekend expected H4 is Sunday's, not Friday's; partial annotation |
| C, missing data | no snapshot; no history; insufficient history; unconverged indicators → unknown (not neutral); gap; off-grid D1; conflicting duplicates; naive or off-grid decision time; `required_count`; invalid relation; view missing; undeclared read; "never a direction or default" across three failure modes |
| D, historical integrity | prefix invariance (+1, +6, +42 future candles: identical view digest, candles and levels); identical combined context id; extra older history changes nothing; event-time levels expose no later pivot; reads after `D` refused; no raw-cluster accessor; window start recorded |
| E, strategies | nothing declared; `mtf` without requirements changes nothing; gate unavailable or missing → `not_evaluable` (not `not_applicable`), contract-valid; gate available → unchanged decision, fingerprint differs; context → caution only; other base timeframe not applied; base unavailable → own handling; foreign context not trusted; TC gate refused; coordinator gives `NO_CANDIDATE`, no candidate |

**Mutation checks (in memory, scratchpad plugin):**

| Defect introduced | Result |
|---|---|
| No truncation | 12 failed, 9 errors |
| Lag and partial-session checks ignored | 2 failed |
| Gate never blocks | 5 failed |
| Undetermined treated as a value | 1 failed |

### 16.5 Day 2 decisions, still open (§13)

| # | Decision | Blocks the reusable layer? | Handling |
|---|---|---|---|
| 1 | Pairings and roles | No | All declarations empty |
| 2 | W1 | No | D1 base has no HTF (`TimeframeRelationError`) |
| 3 | Sunday indicator treatment | No | Annotated; selected partial refused by default; indicators unchanged |
| 4 | Default lag | No | No default: the field is required |
| 5 | HTF window length | **Yes, for live fetch** | `required_count` required; **service fetch not built** |
| 6 | MT5 fetch cost | **Yes, for live fetch** | `market_analysis` and the shadow scheduler fetch nothing |
| 7 | Peers and calendar | No | Same T3 behaviour (`peers=None`; unexplained gaps reject) |
| 8 | Non-UTC clocks | No | Fail closed |
| 9 | Base L-P1 and L-P3 | No | Unchanged and **not fixed**. The HTF side requires T4-accepted windows (no `clock_only`) and event-time levels. **[Historical (2026-11-29). L-P3 was corrected on 2026-12-01 in Range Reversal v2 (§18.12–§18.13), pending independent review; L-P1 unchanged.]** |
| 10 | Coordinator `NOT_EVALUABLE` when nothing is evaluable | No | Coordinator unchanged; it reports `NO_CANDIDATE` and lists `not_evaluable` |
| 11 | Journaling of HTF data | No | Nothing journaled |

**Also open:** the T6 R5 mapping for a TC gate (M4); a contract-violation rule for undeclared reads by a strategy (design §5.5); and the prefix-invariance harness for base T5/T6 (6 Dec task; the HTF tests above cover HTF views only).


## 17. Alignment tests — stale data, incomplete history and timeframe alignment (2026-11-30)

The roadmap's 5 Dec task adds end-to-end alignment, staleness and prefix-invariance tests through the accessors above (`tests/test_data_integrity.py`). They cover:
- simultaneous H1/H4/D1 closures;
- the HTF candle that contains the decision time;
- timezone equivalence;
- the HTF snapshot freshness boundary;
- a stale view under a gate or as context;
- a missing newest candle, which is never substituted;
- forming and after-decision candles;
- overlapping off-grid intervals;
- causal `htf_closed_by`;
- combined-context and base-pipeline prefix invariance.

The full record, including one T4 correction, is in `docs/t4-window-validation-report.md` §15. No HTF requirement was activated.


## 18. Prefix-invariance and no-lookahead harness — roadmap 6 Dec task (2026-11-30)

**States, kept distinct:**
- **Harness and gate:** implemented and passing (offline, synthetic data).
- **Feature calculations:** unchanged.
- **Empirically validated:** no.
- **Feature freeze:** NOT declared. The gate is a precondition for the 7 Dec task, not the freeze itself.
- **Operations:** nothing deployed or activated. Execution stays DISABLED and the shadow scheduler stays OFF.

### 18.1 Coverage inventory

The coverage inventory is the accepted Phase 2 Day 1 audit table (§3). Its text says "23 rows", but **the table has 24 distinct entries**: T1a, T1b, T2, T3, T4, T4-E1, T5a–g and T6a–k. All 24 are covered separately; none is combined or omitted. The audit file itself was not modified.

### 18.2 Architecture

| Part | Role |
|---|---|
| `tests/feature_harness.py` | Scenarios, future-bar variants, the cached pipeline runner, one extractor per feature, and the coverage registry `FEATURES` (entry point, dependencies, tests and limitation per feature) |
| `tests/test_feature_prefix_invariance.py` | 116 test cases |
| `scripts/feature_freeze_gate.py` | The freeze gate (§18.5) |
| `tests/test_feature_freeze_gate.py` | 11 tests proving that the gate blocks |

**Scenarios (7):**
- **H1:** mid-week; exactly 661 candles; 1,200 candles; Monday after the weekend; Friday's last full candle.
- **H4:** mid-week.
- **D1:** at midnight, where H1, H4 and D1 close together.

**Futures (4):**
- **Continuation.**
- **Shock:** ×1.5 prices with wide ranges, far outside the history.
- **Flat:** zero-range bars.
- **One bar.**

**Comparisons:** all exact (canonical JSON or `==`). No numerical tolerance is used, so none can hide a leak. The only `isclose` in the module documents the size of the L-P2 start dependence; it does not decide invariance.

### 18.3 Methods

**Prefix invariance:**
- **Through the system's own historical truncation:** each feature's complete output at T is identical for the bare source and for all four futures, across 7 scenarios, with 24 features × 28 comparisons.
- **Fixed-start series:** EMA20/50/200, RSI14, ATR14, ADX/±DI/DX and the volatility regime are identical, at every index up to T, between a longer input and its prefix. Prefix lengths are p−1, p, p+1, 2p+1, 300, 661 and 1,200.
- **Swings, levels, event-time reconstruction:** confirmed swings at T are identical, and a pivot pending at T is never confirmed by T. Decision-time levels are identical. A context built from a longer window with the same first candle reproduces the candles, ATR, swings, levels, last swings and swing-structure state at T.

**No lookahead:**
- **Forming candle containing the decision time:** it carries prices ×3 and changes **no** feature. It is excluded by T4 and recorded as forming by T1b and E1. Covered on H1, H4 and D1, for all 24 features.
- **Closed-labelled future candles:** they are refused (T4 rejected, E1 fail, R1). No T5/T6 value is computed from them.
- **No hidden state:** evaluating P, then a different market under the same snapshot id, then P again reproduces every post-T2 feature exactly. The input is never mutated.
- **T1/T2:**
  - T1a's verdicts on earlier bars are unaffected by later bars, including invalid ones.
  - T1b never labels a candle closing after the latest tick as `tick_observed`.
  - T2 refuses data retrieved after the analysis time (boundary 1 ms).
- **T3:** gaps ending by T are identical with any future appended.

### 18.4 Coverage matrix (24 features)

| ID | Feature | Entry point | Dependencies | Prefix-invariance tests | No-lookahead tests | Result | Unresolved |
|---|---|---|---|---|---|---|---|
| T1a | bar checks | `live_market.ohlc_issues` / `check_bars` | MT5 rows | truncation; `test_t1_bar_checks_are_prefix_invariant` | same; forming candle | pass | — |
| T1b | closure label | `closure.classify_closure` | tick, retrieval time, step | truncation; `test_t1_closure_labels_use_no_later_evidence` | same; forming; L-P1 | pass | L-P1 |
| T2 | snapshot freshness | `snapshot.build_snapshot` / `evaluate_snapshot` | T1 payload | truncation | `test_t2_refuses_data_retrieved_after_the_analysis_time`; forming | pass | — |
| T3 | session continuity | `continuity.analyse_continuity` | window times, T0 calendar | truncation; `test_t3_continuity_is_prefix_invariant` | forming; future candles; hidden state | pass | — |
| T4 | window validation | `window.validate_window` | T1, T2, T3, E1 | truncation | forming; future; hidden state | pass | — |
| T4-E1 | recency | `recency.assess_recency` | snapshot, T4, T3 | truncation | forming; future; hidden state | pass | — |
| T5a | EMA 20/50/200 | `indicators.ema_series` (via `engine.analyse_window`) | T4 window | truncation; fixed-start series; L-P2 | forming; future; hidden state | pass | L-P2 |
| T5b | RSI14 | `indicators.rsi_series` | T4 window | truncation; fixed-start series | forming; future; hidden state | pass | L-P2 |
| T5c | ATR14 | `indicators.atr_series` | T4 window | truncation; series; event-time; L-P2 | forming; future; hidden state | pass | L-P2 |
| T5d | ADX14, ±DI | `indicators.adx_series` | T4 window | truncation; series | forming; future; hidden state | pass | L-P2 |
| T5e | swing pivots | `structure.find_swings` | T4 window | truncation; `test_t5e_swing_confirmation_is_prefix_invariant`; event-time | same; forming; future; hidden state | pass | — |
| T5f | support/resistance | `structure.support_resistance` / `cluster_levels` | T5c, T5e | truncation; `test_t5f_decision_time_levels_are_prefix_invariant`; event-time | forming; future; hidden state; L-P4 | pass | L-P4 (latent) |
| T5g | volatility regime | `volatility.volatility_regime` | T5c series | truncation; series | forming; future; hidden state | pass | — |
| T6a | features | `features.compute_features` | window, T5 | truncation | forming; future; hidden state | pass | — |
| T6b | consistency check | `features.consistency_check` | window, T5 | truncation | forming; future; hidden state | pass | — |
| T6c | trend regime | `conditions.trend_regime` | T6a | truncation | forming; future; hidden state | pass | — |
| T6d | directional bias | `conditions.directional_bias` | T6a | truncation | forming; future; hidden state | pass | — |
| T6e | trend strength | `conditions.trend_strength` | T6a | truncation | forming; future; hidden state | pass | — |
| T6f | volatility state | `conditions.volatility` | T6a | truncation | forming; future; hidden state | pass | — |
| T6g | momentum | `conditions.momentum` | T6a | truncation | forming; future; hidden state | pass | — |
| T6h | location | `conditions.location` (`features.location_zones`) | T6a | truncation | forming; future; hidden state | pass | L-P4 inherited |
| T6i | swing structure | `features.swing_sequence` / `conditions.swing_structure` | T5e | truncation; event-time | forming; future; hidden state | pass | — |
| T6j | TC setup | `setups.evaluate_trend_continuation` | conditions, features | truncation | forming; future; hidden state | pass | — |
| T6k | decision rules | `decision._evaluate` | all above | truncation | forming; future; hidden state; L-P3 | pass | L-P3 |

**How latest-value features are covered.** T6a–k (and T2–E1) produce one value at the evaluation time, with no per-candle history. A value at an earlier T exists only through the system's own truncation, so their prefix invariance is shown in four ways:
- through truncation with four futures;
- through the forming-candle and future-candle no-lookahead tests;
- through the hidden-state test;
- through the fixed-start invariance of their T5 inputs.

They are not claimed to be invariant to the window **start** (L-P2).

> **Note (2026-12-02):** the "Unresolved" column records the state on 2026-11-30. L-P3 (row T6k) was corrected on 2026-12-01 in Range Reversal v2 (§18.12–§18.13) and is `corrected_pending_review`, not resolved.

### 18.5 Feature-freeze gate

> **Superseded in part by §18.11 (2026-12-01).** The gate now also enforces the known-risk register. While L-P3 is detected and unresolved, a clean harness run is **BLOCKED (exit 1)**, not PERMITTED. The text below is the original record. **Further superseded by §18.12 (2026-12-01):** L-P3 is now `corrected_pending_review`; the gate still reports BLOCKED, with the single reason that the correction awaits independent review.

There was no existing freeze mechanism: the freeze is the 7 Dec roadmap task. The smallest enforceable gate is `scripts/feature_freeze_gate.py`.
- **What it does:** it runs the harness, or reads `--junit FILE`.
- **Exit codes:** 0 PERMITTED, 1 BLOCKED, 2 when the gate itself could not run.
- **It blocks unless all of these hold:**
  - the registry matches the 24 audited IDs;
  - pytest exited 0;
  - the run produced results;
  - nothing failed, errored or was skipped;
  - every feature names prefix and no-lookahead tests, each of which ran and passed.
- **Skips and expected failures:** never counted as passes.
- **Evidence:**
  - the clean run gave 116/116 and PERMITTED (exit 0);
  - each of the six leak mutations in §18.7 gave BLOCKED (exit 1);
  - `tests/test_feature_freeze_gate.py` proves the blocking rules on synthetic results.
- **Rule for 7 Dec:** the freeze must run this gate and may not be declared while it reports BLOCKED.

### 18.6 L-P1 to L-P4 (targeted tests; status unchanged unless stated)

- **L-P1, UNRESOLVED (mitigated):**
  - **The risk is real:** with the server still inside the candle (tick 20 s before close) and the PC clock 90 s ahead, T1b labels the candle `clock_only`, and T2 accepts the 90 s tick age as live.
  - **The mitigation holds:** a consistent snapshot of that situation, built through the real T2 builder with T1's own labels, is **provisional** (`clock_only_closure` only) → R2, opportunity `not_evaluable`, never a candidate.
  - **Unchanged:** the 60 s grace vs 120 s tolerance.
- **L-P2, REMAINS (reproducibility, not lookahead):** a window starting 40 candles earlier changes EMA200 at T, by less than 1%. The pipeline pins the start to the newest 661 candles, so the same T with more history gives identical T5/T6 output. Fixed-start series are exactly prefix-invariant.
- **L-P3, UNRESOLVED (strategy decision).** Superseded by §18.11: it is now **detected behaviourally** and **blocks the freeze**. **[Superseded again by §18.12 (2026-12-01): corrected in Range Reversal v2, `corrected_pending_review`; the freeze stays BLOCKED until independent review.]**
  - **Shown:** at 17 Jun 06:00 a pivot is confirmed at the decision close. Decision-time `ctx.levels` includes it, while event-time `levels_at` at the reaction candle's close does not.
  - **Where it comes from:** Range Reversal reads `ctx.levels` and no `levels_at`, whereas Breakout and Sweep use event-time levels.
  - **To change it:** a change is strategy behaviour and needs a decision, a version bump and regression.
- **L-P4, LATENT (mitigated):**
  - **Event-time levels are exactly invariant:** `levels_at` at T and at 1, 7, 24 and 100 candles earlier is identical from a longer window. Its tolerance uses the ATR known at that moment, and its members were all confirmed by then.
  - **T5 clusters are decision-time only:** their tolerance differs from earlier event-time tolerances.
  - **Not called by production:** the non-causal `level_before`.

### 18.7 Mutation checks (in memory, pytest plugin; nothing on disk changed)

| Leak introduced | Harness | Gate |
|---|---|---|
| EMA peeks one bar ahead | 14 failed | BLOCKED (1) |
| T5 reads the excluded forming candle | 17 failed | BLOCKED (1) |
| Historical truncation removed | 23 failed | BLOCKED (1) |
| `levels_at` uses the latest ATR (L-P4) | 2 failed | BLOCKED (1) |
| Swings confirmed without the right side | 103 failed | BLOCKED (1) |
| T5 cached by snapshot id (hidden state) | 34 failed | BLOCKED (1) |

### 18.8 Results

- **Harness:** 116 passed.
- **Gate tests:** 11 passed.
- **Focused suites:** 32 modules (feature, data-integrity, window, recency, snapshot, T5/T6, closure, sessions, calendar, peers, HTF, indicators, engine, market analysis, strategies, decision, coordination, bar checks) gave 1,419 passed on 3.13.3.
- **Ruff:** check and format clean (253 files).
- **Full suites:** §18.9.

### 18.9 Full suites

Run once each with `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs`; nothing retried or excluded. The `src/`, `tests/` and `scripts/` hashes (288 files) were identical before and after.

| Python | Collected | Passed | Failed | Errors | Skipped | Time | Exit |
|---|---|---|---|---|---|---|---|
| 3.13.3 | 3,821 | 3,820 | 0 | 0 | 1 (POSIX chmod) | 908.0 s | 0 |
| 3.11.8 | 3,821 | 3,819 | **1** | 0 | 1 (POSIX chmod) | 801.7 s | 1 |

**The 3.11.8 failure:** `tests/test_browser_smoke.py::test_switching_timeframe_resets_the_viewport`. The harness captured `net::ERR_NO_BUFFER_SPACE` on `data.js`, the known Edge browser-infrastructure intermittent, not a feature-test failure. It was not retried. Every feature-harness and gate test passed in both runs.

### 18.10 Remaining risks and limitations

- **L-P1 and L-P3:** unresolved and need decisions. **L-P2:** remains by design. **L-P4:** latent. **[Historical (2026-11-30). L-P3 was corrected on 2026-12-01 (§18.12–§18.13) and is `corrected_pending_review`; L-P1 still needs a decision.]**
- **Synthetic data only:** no real history was used.
- **Window start:** latest-value T6 features are not invariant to it (L-P2).
- **Live closure labelling:** the live T1 path (MT5 session) is covered through its pure functions (`check_bars`, `classify_closure`), not end to end with a broker.
- **HTF accessors:** covered by their own prefix-invariance tests (§16, §17); no HTF requirement is active.
- **The gate is a precondition only.** It does not declare the feature freeze, which still needs the 7 Dec acceptance.


### 18.11 Review remediation (2026-12-01): L-P3 blocking, coverage reconciliation, gate verification

> **Historical record (2026-12-01, before the correction).** This section records L-P3 as detected and unresolved, which was its state when written. L-P3 was corrected later the same day in Range Reversal v2 (§18.12) and is now `corrected_pending_review`; the review conditions are addressed in §18.13. The statements below that L-P3 is "unresolved", "not fixed" or that the no-lookahead criterion is "not fully satisfied" describe that earlier state and are kept unchanged as the record.

**States, kept distinct:**
- **Harness:** passes (119/119).
- **L-P3:** **detected and unresolved**, not fixed.
- **Feature freeze gate:** **BLOCKED** on L-P3.
- **Unchanged:** feature and strategy code (`src/` byte-identical to the last full run, 136 files). Range Reversal behaviour is unchanged.

#### L-P3 finding

**Before this remediation, the L-P3 test documented the risk; it did not detect it.** It showed that decision-time levels *can* hold a pivot confirmed after the reaction candle, and that the Range source reads `ctx.levels`. It never showed a Range Reversal decision depending on that pivot. The gate ignored the risks, so a clean run reported PERMITTED.

**The detector now in place:** `detect_lp3`, used by `test_lp3_range_reversal_decision_depends_on_a_pivot_confirmed_after_the_reaction`, is behavioural and deterministic.
- **The scenario:** the standard Range Reversal setup. The support boundary's second pivot is confirmed only at the decision close, *after* the reaction candle closed.
- **With the decision-time levels Range reads today:** the setup is **qualified**.
- **With each level as known at the reaction candle's close:** the same market is **not qualified** (`rr_boundary_not_validated`), because the boundary then has one pivot and needs two.

The decision therefore depends on information that did not exist when the judged candle closed. No data after the decision time is used, so this is a historical-event lookahead, not future data. Under the review it is classified **`production_lookahead`**.

A second test shows the same condition arising from the real pipeline (17 Jun 06:00, synthetic candles).

**Passing vs detected vs resolved:**
- The test passes when the detector agrees with `KNOWN_RISKS["L-P3"]`. While the record says `unresolved`, the defect must be detected.
- **Simulated fix:** an in-memory fix of Range (event-time levels) makes the detector report "not detected", and the test then **fails** ("L-P3 is recorded unresolved but was not detected"). A fix cannot go unnoticed: the record must be changed to `resolved` with evidence of a separately reviewed fix.

#### Known-risk register and gate rules

`tests/feature_harness.KNOWN_RISKS`:

| Risk | Kind | Status | Blocks |
|---|---|---|---|
| L-P1 | contained closure skew | mitigated (containment test passes; decision still open) | no |
| L-P2 | reproducibility | by design (not lookahead) | no |
| **L-P3** | **production lookahead** | **unresolved (detected)** | **yes** |
| L-P4 | latent clustering | mitigated (event-time accessor causal) | no |

The gate also blocks when:
- any of L-P1–L-P4 is missing from the register;
- any risk has an invalid status;
- any risk is `unresolved`;
- a `production_lookahead` risk is not `resolved` (it can never pass as `mitigated` or `by_design`);
- a risk is `resolved` without evidence;
- any risk's detection test did not run and pass.

It also checks the audit reconciliation (`AUDIT_ROWS`).

#### Gate verification (expected = actual for every case)

| Scenario | How tested | Expected | Actual |
|---|---|---|---|
| Clean harness run (real registry) | real gate run; real `--junit` file | 1 BLOCKED (L-P3 only) | 1 BLOCKED, sole reason "L-P3: unresolved production lookahead risk" |
| Clean run, L-P3 hypothetically resolved with evidence | `decide` | 0 PERMITTED | 0 PERMITTED |
| Failing feature test | EMA look-ahead leak injected, real run | 1 BLOCKED | 1 BLOCKED (14 failed) |
| Failing / errored test | `decide` | 1 BLOCKED | 1 BLOCKED |
| Skipped required test | real run with an injected skip (pytest exit 0) | 1 BLOCKED | 1 BLOCKED ("skipped: test_lp4_…") |
| Required test not run | `decide` | 1 BLOCKED | 1 BLOCKED |
| No results / non-zero pytest exit | `decide` | 1 BLOCKED | 1 BLOCKED |
| Missing feature registration (T5f) | `decide` | 1 BLOCKED | 1 BLOCKED |
| Incomplete coverage inventory (T2 without no-lookahead tests; an `AUDIT_ROWS` row removed) | `decide` | 1 BLOCKED | 1 BLOCKED |
| L-P3 unresolved | real run and `decide` | 1 BLOCKED | 1 BLOCKED |
| L-P3 relabelled mitigated / by_design | `decide` | 1 BLOCKED | 1 BLOCKED |
| L-P3 resolved without evidence | `decide` | 1 BLOCKED | 1 BLOCKED |
| L-P3 removed, or its detector not run | `decide` | 1 BLOCKED | 1 BLOCKED |
| Another risk unresolved; empty register | `decide` | 1 BLOCKED | 1 BLOCKED |
| Gate execution error (missing or malformed results file) | `main` | 2 ERROR | 2 ERROR |

All are in `tests/test_feature_freeze_gate.py` (19 tests), apart from the three real runs.

#### Coverage reconciliation: audit row → harness identifier

The audit text says "§3 has 23 rows covering T1a–b, T2, T3, T4, T4-E1, T5a–g and T6a–k". That enumeration is 2 + 1 + 1 + 1 + 1 + 7 + 11 = **24**, and the table has 24 rows, so "23" is a miscount in the audit's text. The accepted audit is unchanged; this reconciliation is recorded in `AUDIT_ROWS` and asserted by a test.

The mapping is one-to-one: every audit row is exactly one harness identifier, and nothing is missing or added. In the table, "truncation" is the prefix test through historical truncation, and "forming / future / state" are the three no-lookahead tests.

| Audit row | Harness ID | Kind (parts) | Prefix-invariance | No-lookahead |
|---|---|---|---|---|
| T1a bar checks | T1a | grouped (ohlc_issues, check_bars) | truncation; bar-check prefix | bar-check prefix; forming |
| T1b closure label | T1b | standalone | truncation; closure evidence | closure evidence; forming; L-P1 |
| T2 snapshot freshness | T2 | grouped (build_snapshot, evaluate_snapshot) | truncation | retrieval-after-analysis; forming |
| T3 session continuity | T3 | standalone | truncation; continuity prefix | forming; future; state |
| T4 window validation | T4 | standalone | truncation | forming; future; state |
| T4-E1 recency | T4-E1 | standalone | truncation | forming; future; state |
| T5a EMA 20/50/200 | T5a | grouped (EMA20, EMA50, EMA200: each its own series case) | truncation; series; L-P2 | forming; future; state |
| T5b RSI14 | T5b | standalone | truncation; series | forming; future; state |
| T5c ATR14 | T5c | standalone | truncation; series; event-time; L-P2 | forming; future; state |
| T5d ADX14, ±DI | T5d | grouped (ADX, +DI, −DI, DX) | truncation; series (all four) | forming; future; state |
| T5e swing pivots | T5e | standalone | truncation; swing confirmation; event-time | swing confirmation; forming; future; state |
| T5f support/resistance | T5f | grouped (support_resistance, cluster_levels) | truncation; decision-time levels; event-time | forming; future; state; L-P4 |
| T5g volatility regime | T5g | standalone | truncation; series | forming; future; state |
| T6a features | T6a | grouped (latest values, slope50, pullback, structure break, swing sequence, levels, volatility, as_of/price) | truncation (whole features object) | forming; future; state |
| T6b consistency check | T6b | standalone | truncation | forming; future; state |
| T6c trend regime | T6c | standalone | truncation | forming; future; state |
| T6d directional bias | T6d | standalone | truncation | forming; future; state |
| T6e trend strength | T6e | standalone | truncation | forming; future; state |
| T6f volatility state | T6f | standalone | truncation | forming; future; state |
| T6g momentum | T6g | standalone | truncation | forming; future; state |
| T6h location | T6h | grouped (location, location_zones) | truncation | forming; future; state |
| T6i swing structure | T6i | grouped (swing_sequence, swing_structure) | truncation; event-time | forming; future; state |
| T6j TC setup | T6j | grouped (evaluate_trend_continuation, select_clearance_level / TC6) | truncation (whole opportunity) | forming; future; state |
| T6k decision rules | T6k | standalone | truncation | forming; future; state; L-P3 |

**Coverage:** all 24 audit rows are covered, by both prefix-invariance and no-lookahead tests. **The no-lookahead criterion is not fully satisfied while L-P3 is unresolved**, and the gate enforces this.

#### Test evidence

**Harness and gate:**
- **Harness:** 119 passed.
- **Gate:** 19 passed.
- **Focused, both interpreters:** harness, gate, data-integrity, strategies, strategy causality, strategy interface and HTF:
  - Python 3.13.3: 439 passed, exit 0;
  - Python 3.11.8: 439 passed, exit 0.

**Full suites:** not re-run. `src/` is byte-identical to the last full run (§18.9), and the changes are confined to tests and the gate script.

**Ruff:** check and format clean (253 files).

#### Remaining limitations

- **L-P3 is unresolved.** Fixing it is a separately reviewed strategy change (decision, version bump, regression), and the freeze stays BLOCKED until then.
- **L-P1 is mitigated, not resolved:** the containment holds (R2), but the 60 s vs 120 s alignment needs a decision. If you prefer, L-P1 can be made blocking too, by setting its status to `unresolved`.
- **L-P2 remains by design. L-P4 is latent but mitigated.**
- **Synthetic data only.**
- **The gate is a precondition** for the 7 Dec feature freeze, which is not declared.


### 18.12 L-P3 correction (2026-12-01): Range Reversal v2, event-time boundaries

**States, kept distinct:**
- **Correction:** implemented (Range Reversal v2).
- **Verification:** tests pass (offline, synthetic).
- **Detector:** reports the defect no longer present, and still catches v1's behaviour.
- **Independent review of the resolution evidence:** NOT done.
- **L-P3 status:** `corrected_pending_review`, **not** `resolved`.
- **Gate:** BLOCKED. The feature freeze is not declared.
- **Not affected:** no empirical validation, deployment or activation.

The Day 1 audit and §18.6/§18.11 remain the historical record of the finding.

#### Root cause

**v1 (`strategy_range.py`)** selected its boundaries from `ctx.levels`: the decision-time T5 clusters, holding every pivot confirmed by the decision close, with tolerance 0.25 × the **latest** ATR.

**What those boundaries then judged:**
- RR2: boundary strength;
- RR3: width;
- RR4: closes in the break lookback;
- RR5: the **reaction candle** `candles[-2]`;
- RR6: the confirmation;
- RR7: the opposite boundary as target.

**The defect:** a pivot confirmed between the reaction candle's close and the decision close could create or strengthen the boundary that validated the reaction. The latest ATR could also merge pivots that were separate clusters at the reaction. No data after the decision time was involved: the leak was later information applied to an earlier event.

Breakout and Sweep already used event-time levels (`known_levels` / `levels_at`).

#### Correction (smallest complete change; shared infrastructure only)

Range Reversal now reconstructs both boundary sides with the existing **`levels_at(ctx, side, reaction_close)`**, where `reaction_close` = the reaction candle's open + one candle.
- **Pivots:** only those whose `confirmed_at_utc` ≤ that close count.
- **Clustering:** T5's own `cluster_levels` at tolerance 0.25 × `atr_at(reaction_close)`.

No new level calculation exists, and the shared T1–T6 features and the other three strategies are unchanged.

**Fail-closed:** if the boundaries cannot be reconstructed, the result is `not_evaluable` (`rr_input_unavailable`); no later level set is substituted. That covers:
- no candle length;
- no ATR at the reaction close;
- an unverifiable pivot record;
- fewer than two candles.

**Evidence:** RR2's evidence records the event time used.

**Thresholds unchanged:** width, break, touch and the confirmation still use `ctx.atr`, the decision-time ATR, which is known at T. All parameters are unchanged. **[Corrected 2026-12-02: the confirmation (RR6) uses no ATR; it compares the last close with the reaction candle's opposite extreme. Width, break and touch use `ctx.atr`. The temporal classification of every ATR use, and the decision on each, is in §18.13.]**

**The break lookback** is judged against the boundaries known at the reaction close: information available when the reaction is judged.

**Versioning:** decisions change, so `STRATEGY_VERSION` 1 → **2** (`range_reversal@v2`), following the strategy convention. The version contract test was updated deliberately: Range v2, Breakout and Sweep still v1.

**Compatibility:**
- **Old records:** journal records written by v1 keep `range_reversal@v1` and are not re-evaluated or rewritten.
- **Comparisons:** v1 and v2 outcomes for the same market can differ. A setup now qualifies only if its boundaries existed when the reaction candle closed.
- **Decision fingerprints:** the decision journal's fingerprint uses each strategy's status, direction and reason codes, so a changed Range outcome changes it.
- **Trend-integration baseline** (`tests/fixtures/tc_regression_baseline_2026-11-26.json`): not regenerated, because it is a historical capture. `test_other_strategies_and_coordination_are_unaffected` now treats Range v2 as a declared post-baseline change:
  - Range's version must be 2, and its outcome must match exactly;
  - Breakout's and Sweep's full-result digests must still match exactly;
  - the coordination digest must still match exactly.

  **Evidence for that treatment:** Range's outcome and the coordination digest were identical in all 17 scenarios. With the version and dependency text set back to v1 values, 16 of 17 Range digests equal the baseline exactly. The 17th differs only by the new RR2 evidence detail: its outcome, codes and evidence values are identical to v1's lookup.

  **[Superseded 2026-12-02 (review condition A, §18.13):** the exemption was replaced by an exact field-wise comparison. Every v2 Range result must hash to the baseline digest after undoing only the five declared changes.]
- **Fixtures:** the strategy fixtures `RANGE_SUPPORT`/`RANGE_RESISTANCE` (and one inline "too narrow" level) were made T5-consistent, with pivots within the clustering tolerance, matching the existing D-4 causality fixtures. The edges the scenarios test are unchanged, and no assertion was weakened.

#### Tests (`tests/test_range_reversal_event_time.py`, 19; L-P3 tests in the harness)

*(19 test cases at the correction. 28 after the review conditions: 5 field-wise equivalence cases in group D and 4 ATR-timestamp tests in group G; see §18.13.)*

| Requirement | Test | Result |
|---|---|---|
| A. Original L-P3 scenario | the late-confirmed support no longer qualifies (`rr_boundary_not_validated`, v2); with v1's lookup reinstated in memory it qualifies | pass |
| B. Confirmation timing | a pivot confirmed **at** the reaction close is available (qualifies); one candle later it is not | pass |
| B. Reconstruction used | boundaries are exactly `levels_at` at the reaction close; the evidence names that time | pass |
| B. Event-time ATR | a large ATR on the decision candle changes nothing; the same ATR at the reaction candle merges the pivots and qualifies | pass |
| C. Prefix invariance | at T: continuation, shock, extra future pivots, a forming candle, a future ATR change. The result, the reaction-time levels and the ATR are identical | pass (5) |
| D. Valid setups preserved | bullish and bearish setups with levels known at the reaction qualify | pass (2) |
| E. Fail closed | no step, no reaction ATR, unverifiable pivot, levels unusable, one candle, unobserved reaction candle: `not_evaluable` / `rr_input_unavailable`, no direction | pass (6) |
| F. Regression guard | v1's lookup reinstated → the guard fails; Range source holds no decision-time level read | pass (2) |
| Detector agrees with the register | `test_lp3_detector_agrees_with_the_risk_register` | pass |
| Detector not weakened | `test_lp3_detector_still_detects_the_original_latest_level_behaviour` | pass |

**Mutation (in memory, v1's lookup reintroduced):** 12 L-P3 tests fail, and the gate reports BLOCKED.

#### Risk register and gate

`KNOWN_RISKS["L-P3"]`:
- **status:** `corrected_pending_review`;
- **test:** the detector;
- **verification_tests:** the 12 tests above;
- **correction:** strategy_range v2;
- **evidence:** this section and the test modules;
- **review:** `{"reviewed": false}`.

**Gate rules:**
- **Blocks while L-P3 is:** `unresolved`; `corrected_pending_review`; `resolved` without evidence; `resolved` without a completed review (reviewer and date); or relabelled `mitigated` / `by_design`.
- **Also blocks if:** any L-P3 detection or verification test did not run or failed.
- **Other risks and coverage conditions:** keep their blocking rules.
- **Modules run:** the gate runs both the harness and the L-P3 module.

**Only the user's review may set L-P3 to `resolved`.** The real gate today reports **BLOCKED (exit 1)**: 139/139 passed, single reason "L-P3: corrected; resolution evidence awaiting independent review".

#### Full regression (after the correction)

Run once each with `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs`; nothing retried or excluded. The `src/`, `tests/` and `scripts/` hashes (289 files) were identical before and after.

| Python | Collected | Passed | Failed | Errors | Skipped | Time | Exit |
|---|---|---|---|---|---|---|---|
| 3.13.3 | 3,857 | 3,856 | 0 | 0 | 1 (POSIX chmod) | 848.2 s | 0 |
| 3.11.8 | 3,857 | 3,856 | 0 | 0 | 1 (POSIX chmod) | 751.4 s | 0 |

**Focused suites:** 752 passed on each interpreter, covering the Range event-time tests, the harness, the gate, strategies, causality, interface, identity, records, integration, ATR window, HTF, data integrity and trend integration.

#### Remaining limitations

- **Pending review:** the L-P3 resolution evidence awaits independent review, and the freeze stays BLOCKED until then.
- **Decision-time ATR for thresholds:** Range's width, break and touch thresholds still use the decision-time ATR. That is known at T, so it is not lookahead, but it is not the reaction-time ATR. **[Settled in §18.13: width (RR3) and break (RR4) are decision-time by design and are retained. The touch tolerance (RR5) is a residual event-time inconsistency; a correction is proposed there and awaits a decision.]**
- **Not validated on real data:** synthetic evidence only.
- **Old records:** v1 journal records remain v1.
- **Other risks:** L-P1 (mitigated, decision open), L-P2 (by design), L-P4 (mitigated) are unchanged.


### 18.13 Independent review conditions (2026-12-02): integration comparison, ATR timing, documentation

**States, kept distinct:**
- **Review verdict received:** "accept with conditions" for the L-P3 technical correction.
- **This section:** addresses the three conditions. It does **not** complete the review.
- **L-P3:** `corrected_pending_review`. The register, its review fields and the gate are unchanged.
- **Gate:** BLOCKED.
- **Production code:** `strategy_range.py` is **byte-identical** to the reviewed v2 (SHA-256 `25298957…0815`). Only tests and documentation changed.
- **Validation:** synthetic only. No empirical real-market validation has been performed.

**Summary of the L-P3 correction (for readers starting here):**
- **The original defect:** v1 judged the reaction candle with the decision-time T5 levels. A pivot confirmed after the reaction candle closed could therefore create or strengthen the boundary that validated it (event-time hindsight; no data after T was involved).
- **The correction (v2):** both boundaries are rebuilt with `levels_at(ctx, side, reaction_close)`:
  - only pivots whose `confirmed_at_utc` (the confirming candle's close, set by `structure.find_swings`) is at or before the reaction close count;
  - they are clustered with T5's `cluster_levels` at 0.25 × `atr_at(reaction_close)`, the ATR of the last candle closed by then (`closed_by`).
- **Fail-closed:** a missing candle length, a missing reaction-time ATR, an unverifiable pivot record or too few candles gives `not_evaluable` / `rr_input_unavailable`. No decision-time level set is ever substituted.

#### Condition A: Trend-integration comparison

**The weakness.** The baseline (`tests/fixtures/tc_regression_baseline_2026-11-26.json`) stores only a full-result digest for each non-TC strategy. The 2026-12-01 change therefore exempted Range from the digest check and compared only its version, status and the coordination. With that exemption an injected change to a Range evidence value, an extra field, a wrong RR2 timestamp or an undeclared dependency change all **passed** the old test. Only an extra reason code was caught, measured by in-memory mutation against the old test file.

**The replacement** (`test_trend_integration.py`, `range_as_baseline`):
1. Each v2 Range result has exactly the declared v2 changes undone.
2. Each declared field is first checked against its exact expected v2 value.
3. The result must hash, byte for byte, to the stored baseline digest.

Every other field is therefore identical to the pre-change baseline: setup status, direction, reason codes, applicability, selected level, structure reference, level check, invalidation, evidence ids, outcomes, observed values and thresholds, events, annotations, cautions, limitations, parameters and their fingerprint, market context, timestamps, summary and candidate.

Breakout and Sweep keep their full-result digest comparison, unchanged.

**Fields excluded (each restored, never ignored), and why:**

| Field | v2 value checked | Restored v1 value | Why the change is expected |
|---|---|---|---|
| `strategy_version` | 2 | 1 | Decisions can change, so the version changes (strategy rule) |
| `strategy_ref` | `range_reversal@v2` | `range_reversal@v1` | Derived: `<id>@v<version>` |
| `evaluation_id` | Must equal `evaluation_id(ref, parameter_set, fingerprint, context_id)` | Recomputed from the v1 ref | A content hash whose inputs include `strategy_ref` |
| `dependencies[2]` | "T5 support/resistance boundaries, reconstructed at the reaction candle's close (levels_at)" | "T5 support/resistance boundaries" | The dependency now names the event-time reconstruction |
| RR2 evidence `detail` | Must match the v2 text, with its timestamp **equal to the reaction candle's close** (as_of − one candle) | Absent (pass) or the v1 text (fail) | New evidence recording when the boundaries were taken |

**Evidence that the comparison is exact.**
- **Baseline reproduced:** the hash-verified v1 source, registered in memory, reproduces the stored baseline digest in 17/17 scenarios on both Python 3.13.3 and 3.11.8. Across the regression set, v1 and v2 differ in exactly these five fields.
- **Nothing extra excluded:** `test_the_declared_v2_changes_are_the_only_range_differences` asserts that the mapping changes only the declared paths. RR2's detail is declared only where RR2 was evaluated.
- **Mutations caught:** each of the five injected defects above now fails 4 to 68 tests.

**Coordination.**
- `test_other_strategies_and_coordination_are_unaffected` still compares the final state, the preferred strategy and the full coordination digest with the baseline.
- `test_coordination_is_identical_for_the_v2_and_the_v1_equivalent_range_result` shows the coordinator's output does not depend on any declared change.

**Limitation stated, not hidden.** No regression scenario produces a qualified Range candidate: the set covers trend markets, where Range is `not_applicable` in 15 scenarios, `not_qualified` in 1 and `not_evaluable` in 1. A candidate carries `strategy_ref` and a `candidate_id` hash, which the mapping does not restore, so a candidate there fails explicitly. Qualified and rejected Range setups are compared field-wise in `test_range_reversal_event_time.py::test_d_event_time_boundaries_change_nothing_when_the_levels_existed_at_the_reaction`. Five setups (bullish, bearish, confirmation missing, no reversal, too narrow) give a result identical in every field to the decision-time lookup, where every boundary pivot was confirmed before the reaction.

#### Condition B: Decision-time vs event-time ATR

**The rule adopted for classification:**
- An observation that constitutes the **historical reaction event** should be judged with information available at that event.
- A property of the **setup as a whole at the decision time** (viability of a trade entered now, current state of the range) uses decision-time information.

**Precedent in this codebase:**
- Breakout scales its hold and retest tolerances by each candle's own ATR (`c.atr`).
- Sweep scales its penetration depth by the extreme candle's ATR.
- TC4 scales each pullback distance by that candle's `atr_j`.

In a real context `ctx.atr` is the ATR of the decision candle, `candles[-1]` (T5's latest ATR14; `context_at` uses `known[-1].atr`). The ATR is Wilder's, period 14: ATR(T) = (13·ATR(T−1) + TR(T)) / 14.

| # | Use in `strategy_range.py` | ATR evaluated at | Consumed by | Class | Decision and justification | Test |
|---|---|---|---|---|---|---|
| 1 | `ctx.atr is None` → `not_evaluable` | Decision candle (T) | Availability gate | Decision-time | **Retain.** Fail-closed input check; judges nothing historical | existing |
| 2 | `levels_at` → `atr_at(ctx, reaction_close)` | Reaction candle (T−1) | Clustering tolerance 0.25 × ATR for both boundaries | **Event-time** | **Retain (the L-P3 correction).** The boundaries must be those that existed when the reaction happened | `test_b_clustering_…`, `test_g_boundary_clustering_uses_the_atr_known_at_the_reaction_close` |
| 3 | `width = (res.low − sup.high) / atr` | T | RR3 width ≥ 3 ATR | Decision-time | **Retain.** Spec RR-P4 is "cost and R:R viability": a property of the trade entered at T, whose target is the opposite boundary. The boundaries are event-time; their width is judged at T | `test_g_width_is_judged_with_the_decision_time_atr` |
| 4 | `up/down = edge ± 0.25 × atr` | T | RR4 break: every close of the last 10 candles | Decision-time | **Retain.** Spec RR-P7 asks whether the range is broken as of the decision. The closes are facts; one current margin decides whether any of them was a significant break. It judges the setup's current state, not the reaction. It differs from Breakout's per-candle hold margin, which answers a different question (did a breakout hold candle by candle) | `test_g_break_thresholds_use_the_decision_time_atr` (threshold **and** decision) |
| 5 | `tol = 0.25 × atr` | T | RR5 touch: did the **reaction candle** (T−1) reach the boundary zone? | Decision-time scale on an event-time observation | **Residual inconsistency, documented; correction proposed, not applied.** See below | `test_g_touch_tolerance_uses_the_decision_time_atr_documented_residual` |
| 6 | Break-line annotations (`up`, `down`) | T | Display only | Decision-time | Retain (same values as #4) | — |

RR6 confirmation (`last.c` beyond the reaction's opposite extreme) and RR7 opposite boundary (shared target contract) use no ATR.

**RR5, the residual.**
- **What it does:** the touch test judges the reaction candle, the historical event the setup rests on, with ATR(T), which includes the confirmation candle's true range. Information that arrived **after** the reaction can therefore decide whether the reaction counts. The size of that effect is 0.25 × (TR(T) − ATR(T−1)) / 14. For example, a confirmation candle with TR = 3 × ATR widens the tolerance by about 0.036 ATR.
- **Demonstration:** `test_g_touch…` shows a reaction low of 1.10028 is not a touch at the reaction candle's ATR (tolerance edge 1.10025), but becomes a qualifying touch when the decision candle's ATR is 0.0012.
- **What it is not:** it uses nothing after T, so it is prefix-invariant (group C), and it creates or strengthens no structure, which was the substance of L-P3.
- **Classification:** a minor, bounded residual of the same family (later information applied to an earlier event), and inconsistent with how Breakout, Sweep and TC4 judge past candles.

**Proposed smallest correction (not applied; needs a decision):** *[Adopted 2026-12-02 as `range_reversal@v3`, §18.14. The table rows and text in this subsection describe v2.]*
- **Change:** in `strategy_range.py`, replace `tol = p.rr_touch_tolerance_atr * atr` with `tol = p.rr_touch_tolerance_atr * reaction.atr`. If `reaction.atr` is None, return `not_evaluable` / `rr_input_unavailable` (fail closed).
- **Scope:** that one line plus the guard. No change to clustering, width, break, other strategies, T1–T6, the coordinator or Phase 4.
- **Measured impact (in memory, nine Range, strategy, integration, prefix and data-integrity modules, 677 tests):** exactly **1** test changes, the RR5 characterisation test, which is written to flip deliberately. The trend-integration baseline comparison, all prefix-invariance tests and all other Range tests are unaffected.
- **Decisions it needs:** whether to adopt it; and the version, either folding into v2 (v2 has not been deployed, so no v2 journal record exists) or v3 under the strategy-version rule.
  **[Correction (2026-12-02): the parenthesis above was wrong when written. A backend (`python -m johanna`, started from a `cmd.exe` window) had loaded v2 from the working tree at 2026-12-02 17:41:36 UTC, before this section was written; the author did not check. v2 decision records may therefore exist; they have not been inspected (no production journal access was authorised). The correction was adopted as `range_reversal@v3`, not folded into v2: see §18.14.]**

**Alternative considered for RR4 and rejected:** judging each recent close by its own ATR (Breakout's convention). It would answer "was each close a significant break at its own time" rather than "is the range broken now". Its impact was measured too: only the RR4 test, strengthened to pin the decision, fails.

#### Condition C: Documentation reconciliation

Every L-P3 reference was reviewed. **Historical** references were kept and labelled; **inconsistent** ones received a dated label or forward pointer; **current** ones were checked and left unchanged.

| Location | Class | Action |
|---|---|---|
| §10.3 Range L-P3 row ("remains UNRESOLVED", v1 line numbers) | Inconsistent | Labelled historical, with a pointer to §18.12–§18.13 |
| §12 L-P3 row ("Unresolved"; "Decision needed") | Inconsistent | Labelled historical; decision recorded |
| §13 item 9 | Inconsistent | Pointer: L-P3 decided and corrected; L-P1 still open |
| §14 "base-TF L-P1/L-P3 fixes" outside Day 3 scope | Historical (accurate) | Unchanged |
| §15 AC3 "L-P3 treatment §10.3" | Historical (accurate) | Unchanged |
| §16.5 row 9 ("not fixed") | Inconsistent | Labelled historical |
| §18.4 matrix, T6k "Unresolved: L-P3"; §18.11 coverage table | Historical | Note added under the §18.4 matrix; §18.11 covered by its banner |
| §18.5 banner (pointer to §18.11 only) | Inconsistent | Extended to §18.12 |
| §18.6 L-P3 bullet | Inconsistent | Pointer to §18.12 |
| §18.10 L-P1/L-P3 bullet | Inconsistent | Labelled historical |
| §18.11 (whole section) | Historical record | Banner added at its top; text unchanged |
| §18.12 "the confirmation uses `ctx.atr`" | Inaccurate | Corrected (RR6 uses no ATR) |
| §18.12 trend-integration treatment; test count 19; ATR limitation | Superseded | Pointers to this section |
| `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` Range row and the version list | Current, incomplete | `range_reversal@v2` and the ATR timing added |
| `JOHANNA_OUTSTANDING_WORK_REGISTER.md` row 10 (no v2), no L-P3 entry | Inconsistent | Row 10 updated; row 31 added (L-P3 review status) |
| `JOHANNA_CURRENT_STATUS.md` (no L-P3) | Inconsistent | One dated L-P3 row added. The surrounding strategy-state row is older and was not otherwise changed |
| Day 1 audit (`JohannaResearch/audits/…FEATURE_AUDIT.md`) | Historical, accepted | Unchanged (outside the repository) |
| `docs/ui-redesign-and-trading-configuration.md` | Current | Unchanged |
| `strategy_range.py`, `feature_freeze_gate.py`, `KNOWN_RISKS`, test docstrings | Current | Unchanged |

#### Tests added or changed

**`tests/test_trend_integration.py`:**
- **Changed:** `test_other_strategies_and_coordination_are_unaffected` (exemption removed).
- **Added:** `test_range_reversal_matches_the_baseline_except_its_declared_v2_changes`, `test_the_declared_v2_changes_are_the_only_range_differences` and `test_coordination_is_identical_for_the_v2_and_the_v1_equivalent_range_result`, 17 scenarios each.

**`tests/test_range_reversal_event_time.py`:** 19 → 28 test cases.
- **D:** `test_d_event_time_boundaries_change_nothing_when_the_levels_existed_at_the_reaction`, 5 cases.
- **G:** four ATR-timestamp tests.

#### Verification (2026-12-02)

| Run | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Focused: trend integration, Range event-time, harness, gate, strategy interface, strategies, integration and coordination, causality, records, identity, ATR window, autonomy, data integrity, HTF, operations (15 modules) | 871 passed, exit 0 | 871 passed, exit 0 |
| Real feature-freeze gate | 148/148 harness cases passed; **BLOCKED**, exit 1, sole reason "L-P3: corrected; resolution evidence awaiting independent review" | same |
| Full suite (`pytest -q -p no:cacheprovider -rfEs`, run once each, nothing retried or excluded) | 3,978 collected: **3,977 passed, 0 failed**, 1 skipped (POSIX chmod), exit 0, 1,359.7 s | 3,978 collected: **3,977 passed, 0 failed**, 1 skipped (POSIX chmod), exit 0, 1,297.4 s |
| Ruff (check and format, changed files and `src tests scripts`) | clean | — |

**Hash check:** the `src/`, `tests/`, `scripts/` and `docs/` hashes were identical before and after the two full runs. This verification table was added to this document afterwards, and that documentation-only edit was followed by a re-run of the tests that read documents.

**v1's lookup reintroduced in memory:** the same 12 L-P3 tests fail as before (136 passed), and the gate reports BLOCKED.

#### Remaining for independent review

- The reviewer's assessment of conditions A–C.
- A decision on the proposed RR5 correction, and on the version if adopted. *[Decided 2026-12-02: adopted as `range_reversal@v3`, §18.14.]*
- L-P3 stays `corrected_pending_review` and the freeze gate stays BLOCKED until the review is recorded. Only the user's review may set `resolved`.


### 18.14 Range Reversal v3 (2026-12-02): RR5 touch tolerance at event time

**States, kept distinct:**
- **Implemented (source):** `range_reversal@v3` is the registered version.
- **Tested:** offline, synthetic.
- **Not deployed:** the running backend (below) still runs v2 in memory until it is restarted. No restart or deployment was performed.
- **Not empirically validated.**
- **L-P3:** `corrected_pending_review`. The register is unchanged (its `correction` text still describes the v2 boundary correction, which v3 keeps).
- **Gate:** BLOCKED.
- **Independent review:** required. This section does not accept anything.

#### Why a new version (v2 was loaded by a running backend)

**What was found (read-only operating-system process information only):**
- A Johanna backend, `python.exe -m johanna` (PID 28396, with two MT5 worker processes), was started from a `cmd.exe` window at **2026-12-02 17:41:36 UTC**.
- That interpreter imports `johanna` from this working tree (`src/johanna`), where `strategy_range.py` was v2 (`STRATEGY_VERSION 2`, unchanged since 2026-12-01 18:12 UTC).
- The `data/` directory was being written to.

**Not inspected:** the production journal was not read (no authorisation), so whether v2 decision records exist is **unknown**. A decision record is captured on every analysis or risk request, so they may well exist.

**Consequence:**
- Folding the correction into v2 would give two behaviours one label, so it was adopted as v3.
- §18.13's earlier statement that v2 had not been deployed was wrong and is corrected there.

**The running process:**
- Editing the source does not change that process: modules are imported at start-up.
- Its worker processes import only `live_market` and the MT5 adapter, never strategy code. This was checked: importing `johanna.live_market` loads no `strategy_*` module.
- It therefore keeps evaluating v2 until it is restarted, and the restart is the user's decision.

#### The v2 / v3 behavioural boundary

| Rule | v2 | v3 |
|---|---|---|
| Boundaries (L-P3) | `levels_at(ctx, side, reaction_close)`: pivots confirmed by then, clustered at 0.25 × `atr_at(reaction_close)` | **Unchanged** |
| Reaction-time ATR validity | Not checked separately. `None` already failed closed through `levels_at`; a non-finite or non-positive value would have reached the clustering | **Required present, finite and positive** (and not a bool), checked before it is used anywhere; otherwise `not_evaluable` / `rr_input_unavailable`. The decision-time ATR is **never** used as a fallback |
| RR5 touch tolerance (reaction candle) | 0.25 × `ctx.atr` (decision candle) | **0.25 × `atr_at(ctx, reaction_close)`** (the ATR known at the reaction candle's close) |
| RR3 width, RR4 break, availability gate, RR6, RR7 | as §18.13 | **Unchanged** |
| `DEPENDENCIES` | six entries | the same six, plus "ATR at the reaction candle's close (atr_at) for the RR5 touch tolerance" |
| `STRATEGY_VERSION` / `strategy_ref` | 2 / `range_reversal@v2` | 3 / `range_reversal@v3` |

**v2 stays reproducible.**
- `evaluate(ctx, p, version=2)` applies v2's rules, for interpreting historical v2 records; `SUPPORTED_VERSIONS = (2, 3)`; any other version raises `ValueError`.
- The registry evaluates only v3.
- **Exactness:** `test_h_v2_is_reproduced_exactly` compares `version=2` with the reviewed v2 source in every field, across 12 cases, including the near-touch cases where v2 and v3 differ, and v2's handling of an invalid ATR. The reviewed source is a frozen copy, `tests/fixtures/strategy_range_v2_reviewed_2026-12-01.py.txt`, whose SHA-256 is pinned at `25298957…0815`, the reviewed v2.

#### Compatibility and migration

- **No migration and no rewrite.** Stored v2 records keep `range_reversal@v2`.
  - `record_id`, `evaluation_id` and `candidate_id` are content hashes that include `strategy_ref`, so v2 and v3 never share an identity.
  - Readers and reporting (journal API, decisions page, strategies page, shadow evaluation) pass `strategy_ref` through and assume no version.
- **Schema validation is registry-relative.** `validate_decision_record` checks a record against the *current* registry. A stored v2 record therefore reports exactly one problem under v3: "strategy_version does not match the registry (3)".
  - The journal validates only at write time, so stored v2 rows remain `records_valid: true` as written.
  - Against the v2 registry, a v2 record is fully valid.
- **Activation fails closed.** `activation._check_record` refuses a stored v2 decision under v3 ("recorded 'range_reversal@v2', the registry is 'range_reversal@v3'"). This is the existing rule (it applied the same way at v1 → v2), not a new one. Execution remains DISABLED regardless.
- **Fingerprint (frozen architecture §3.3, unchanged):** the analysis fingerprint has no strategy version.
  - The same symbol, timeframe and closed candle with **identical** conclusions under v2 and v3 is one decision observed twice; the stored first occurrence's evidence, v2's, is kept.
  - Any differing conclusion is a new, linked row.
  - This can only happen for the candle current when a restart switches versions. It is pinned by `test_the_fingerprint_has_no_strategy_version_pinned_pre_existing_property`. Adding versions to the fingerprint would change decision identity for every record and is a separate architectural decision.
- **Comparisons across versions** must group by `strategy_ref`. v2 and v3 differ only where the reaction-time and decision-time ATRs differ enough to move a reaction across the touch tolerance, or where the reaction-time ATR is invalid.

#### Tests

**`tests/test_range_reversal_event_time.py`:**
- `test_a` now expects version 3 and checks that v2 gives the same L-P3 outcome.
- `test_e_…_fails_closed`, a registered verification test whose name is unchanged, now also covers a non-finite, zero, negative and bool reaction-time ATR.
- New `test_e_…_in_both_versions` runs the five original cases under v2 and v3.
- The RR5 characterisation test became `test_g_v2_touch_tolerance_used_the_decision_time_atr` (`version=2`).
- **New group H:**
  - the registry runs v3;
  - v3's RR5 threshold uses the reaction-time ATR, both directions of the near-touch case;
  - v3 never falls back to the decision-time ATR, seven invalid values;
  - v2 is reproduced exactly against the oracle, 12 cases;
  - v2 and v3 agree wherever the two ATRs coincide, 9 cases;
  - unsupported versions are refused.

**New `tests/test_range_reversal_versions.py` (15 tests):**
- distinguishable results, records, evaluation and candidate ids;
- Trend Continuation, Breakout and Sweep identical under both registries;
- a journalled v2 decision read back unchanged after the switch, and still valid against v2;
- activation's explicit version refusal;
- the fingerprint property;
- coordination unaffected by the Range version, including a qualified candidate.

**Other test changes:**
- `tests/test_trend_integration.py`: the declared-change mapping now runs from v3 to the v1-era baseline (version 3, `@v3`, exact v3 dependency tuple). All 17 scenarios still hash to the baseline, because no regression scenario reaches RR5.
- `tests/test_strategy_interface.py`: expects Range version 3.

**Deliberately affected tests, demonstrated by running the pre-v3 test files against v3:** exactly 3 fail, each for the intended reason.
- `test_a`: the version is 3, not 2.
- The RR5 characterisation test: the threshold is 1.10025, from the reaction-time ATR, instead of 1.1003.
- The interface version test: version 3.

Every other pre-v3 test passes, including all 12 registered L-P3 verification tests and the width and break pins.

#### Verification (2026-12-02)

| Run | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Focused: the Range modules, trend integration, harness, gate, strategy interface, strategies, integration, causality, records, identity, ATR window, autonomy, activation, decision journal, data integrity, HTF, operations (18 modules) | 1,054 passed, exit 0 | 1,054 passed, exit 0 |
| Real feature-freeze gate | 198/198 harness cases passed; **BLOCKED**, exit 1, sole reason "L-P3: corrected; resolution evidence awaiting independent review" | same |
| Full suite (`pytest -q -p no:cacheprovider -rfEs`, run once each, nothing retried or excluded) | 4,043 collected: **4,042 passed, 0 failed**, 1 skipped (POSIX chmod), exit 0, 842.6 s | 4,043 collected: **4,042 passed, 0 failed**, 1 skipped (POSIX chmod), exit 0, 767.0 s |
| Ruff check and format (`src tests scripts`) | clean | — |

**Hash check:** the `src/`, `tests/`, `scripts/` and `docs/` hashes were identical before and after the full runs. This table was added to this document afterwards, and that edit was followed by a re-run of the tests that read documents.

**Mutation (in memory; nothing on disk changed):**

| Injected change | Result |
|---|---|
| v3 reverts RR5 to the decision-time ATR | Caught by `test_h_v3_touch_tolerance_…` |
| v3 falls back to the decision-time ATR when the reaction-time ATR is unusable | 11 failures (test E and test H) |
| The v2 path drifts from the reviewed v2 | 4 failures, including the v2 oracle |
| v1's lookup reintroduced | 16 failures; gate **BLOCKED** |


#### Review conditions on v3 (2026-12-03)

The independent review accepted v3 with three conditions. They are addressed with two small source changes in `strategy_range.py` and new tests. v2's behaviour, the v2 oracle (SHA-256 `25298957…0815`), the RR5 correction, the L-P3 boundaries, RR3, RR4 and the availability gate are unchanged, as are the journal, the coordinator, the other strategies, the risk register and the gate.

- **A. Different v2/v3 conclusions in the journal (verified against the actual contract).**
  - `test_different_v2_and_v3_conclusions_for_one_candle_are_distinct_linked_journal_rows` uses a synthetic near-touch setup on one candle and context. The reaction low is 1.10028, the decision-candle ATR is 0.0012 and the reaction-candle ATR is 0.0010.
  - **Different conclusions:** v2 is `qualified` (coordination `BELOW_ESTIMATED_MINIMUM`, estimate 1.64 < 2), while v3 is `not_qualified` / `rr_no_reversal_evidence` (coordination `NO_CANDIDATE`). The fingerprints differ.
  - **Distinct rows:** journalled in a temporary journal, v3 is a **new row**, not an observation, and each row has one observation.
  - **Linked:** the new row's `previous_decision_id` is the v2 row and its `supersession_chain` is `[v2 row]`; the v2 row reads `SUPERSEDED`, with its stored evidence byte-identical.
  - **Own identity:** each row keeps its own `strategy_ref` (`@v2` / `@v3`), `strategy_version`, `record_id`, `evaluation_id`, status and reasons, and both are `records_valid`.
  - **Precision added:** the journal compares a new evaluation only with the **latest** row for that symbol and timeframe (`test_journal_deduplication_is_against_the_latest_row_only`).
    - An identical repeat of the latest row is an observation, so the identical-conclusion deduplication is preserved.
    - Returning to an earlier conclusion after a different one is another new linked row.
- **B. ATR validation hardened.**
  - **The defect:** `math.isfinite` raises `OverflowError` for an integer too large for a float, so a reaction-time ATR of 10⁴⁰⁰ raised an uncaught exception (reproduced before the change).
  - **The fix:** `_usable_atr` now returns `False` on `OverflowError`, `TypeError` or `ValueError`, and keeps rejecting non-numbers, bools, zero, negatives and non-finite values. The result is the existing `not_evaluable` / `rr_input_unavailable`, with no decision-time fallback.
  - **Tests:** the huge integer, its negative, and 13 further invalid values are rejected; valid finite positive ints and floats are accepted.
  - **v2 path:** unchanged, because it must reproduce v2 exactly. An astronomically large reaction ATR there raises in `levels_at`, exactly as the reviewed v2 does.
- **C. Strict version validation.**
  - **The defect:** `3.0 in (2, 3)` is true, so `version=3.0` was accepted and produced `strategy_version: 3.0`, a float in an identity field (reproduced before the change).
  - **The fix:** only an actual `int` 2 or 3 is accepted. Bools are rejected explicitly, and floats, strings, `None`, complex numbers, lists and other integers raise `ValueError` ("unsupported range_reversal version").
  - **Tests:** 14 rejected values; versions 2 and 3 keep an exact `int` identity.


### 18.15 L-P3 closure (2026-12-03): independent review accepted

**Outcome.** The independent reviewer accepted all three outstanding conditions on the Range Reversal v3 correction. The user recorded the outcome; the reviewer's identity is not recorded in the repository.
- **A. Distinct journal rows:** different v2/v3 conclusions for one candle become distinct, linked journal rows; the v2 row is superseded with its evidence unchanged; identities are kept; deduplication compares only with the latest row.
- **B. ATR validation:** an ATR too large for a float, and every other invalid ATR, fails closed (`not_evaluable` / `rr_input_unavailable`); valid ATRs are accepted.
- **C. Strict versions:** only the integers 2 and 3 are accepted as versions.

**Evidence reviewed.**
- **Full suite:** 4,085 collected, 4,084 passed, 0 failed, 1 skipped (POSIX chmod), on both Python 3.13.3 and 3.11.8.
- **Focused tests:** 1,095 passed on each.
- **New A–C tests:** 41 passed on each.
- **Gate at review time:** 237/237 harness cases, still BLOCKED, because the outcome had not yet been recorded.
- **v2 preserved:** the frozen v2 source (`tests/fixtures/strategy_range_v2_reviewed_2026-12-01.py.txt`) still hashes to `25298957…0815`.

**Recorded.** `tests/feature_harness.py` → `KNOWN_RISKS["L-P3"]`:
- `status: "resolved"`;
- `review.reviewed: true`, a reviewer note, `date: "2026-12-03"`, and a record of A–C;
- the evidence and correction text now cover v2 and v3.

The gate tests that pin "the real registry today" were updated deliberately:
- the clean real-registry run is now PERMITTED, and a single failing L-P3 verification test still BLOCKS;
- the pending-review blocking rule is kept as a hypothetical test.

No gate rule changed.

**Gate result after recording** (`<venv>/Scripts/python.exe scripts/feature_freeze_gate.py`): **`FEATURE FREEZE (harness criterion): PERMITTED`, exit 0**, on both interpreters. 237/237 harness cases passed. Risks: L-P1 mitigated, L-P2 by design, L-P3 resolved, L-P4 mitigated.

**What this is not.**
- **Not the feature freeze.** The gate is a precondition only. The freeze is the Phase 2 Day 8 roadmap task: Phase 2 acceptance and a frozen, versioned feature contract v1. Neither has been done, so **the feature freeze is not declared**.
- **Open item:** the L-P1 decision (60 s grace versus 120 s tolerance), which is mitigated and non-blocking.
- **Not deployed.** Range Reversal v3 is implemented and tested in source only. The backend started on 2026-12-02 at 17:41:36 UTC still runs **v2**, loaded at start-up. v3 is **not deployed or activated**, no restart was performed, and whether v2 decision records exist is unknown because the production journal has not been inspected.
  **[Correction (2026-12-03, 10:46 UTC): the sentence above was wrong by the time this section was finalised.** A read-only process listing shows that the 2026-12-02 backend (PID 28396) is no longer running. A backend `python.exe -m johanna` (PID 35416, with two worker processes) was started at **2026-12-03 08:22:19 UTC** from a `cmd.exe` window opened at 07:03:24 UTC. Claude did not start, stop or restart it: it was a user-controlled restart. `strategy_range.py` (`STRATEGY_VERSION = 3`) was last modified at 07:17:48 UTC, before that start, so the running backend **most likely loaded v3**. This is inferred from file times, not verified inside the process. v3 is therefore probably live in the running backend through the user's restart, and v2 and v3 decision records may both exist (the production journal has not been inspected). The M15 changes (Python edits from 10:25 UTC) are not loaded by that process. See `docs/JOHANNA_M15_IMPLEMENTATION.md` §E.]**

**Temporary demonstration sign-in (user decision, 2026-12-03).** The frontend's client-side sign-in, with credentials held in static files, is knowingly retained for the current development and demonstration phase. Proper, backend-enforced authentication is deferred to a future authorisation-system implementation. This is an acknowledged limitation, not an open task. See `docs/ui-redesign-and-trading-configuration.md` §9.

## 19. M15 base with H4 context — first activation of the HTF layer (2026-12-03)

- **What is active:** `build_timeframe_view` (§5–§8) now runs in the analysis service for one relation, **H4 → M15** (`market_analysis.HTF_CONTEXT`). The result is reported as the envelope's `htf_context`: `role: "context"`, `used_by_decisions: false`.
- **What is not active:** no strategy declares a `TimeframeRequirement`, so `build_multi_timeframe_context` and the `mtf` input of `evaluate_strategies` stay unused. No decision reads H4.
- **Policy applied:** A1–A12 and M1 as designed:
  - lag 0 (a lagging selection gives `htf_stale`);
  - partial-session H4 candles are refused (`htf_partial_session`);
  - a UTC-proven server clock is required;
  - a failed read gives `htf_no_snapshot`;
  - unavailable context carries reasons and never a default direction.
- **Relations:** `check_relation` accepts (H4, M15), (H1, M15) and (D1, M15). Only H4 → M15 is wired.
- **Evidence:** `tests/test_m15.py` and `tests/test_htf_context.py` (synthetic). The full record and open decisions D1–D10 are in `docs/JOHANNA_M15_IMPLEMENTATION.md`. Not deployed and not empirically validated.

## 20. Phase 2 Day 8: feature contract v1 prepared (2026-12-03)

- **Feature contract v1** is PREPARED in `docs/JOHANNA_PHASE2_DAY8_ACCEPTANCE.md` §3. The harness criterion is PERMITTED. User acceptance is pending, and **the feature freeze is not declared**.
- **L-P1** was investigated (§2.1 there):
  - only `tick_observed` candles (server evidence) form an accepted window, for any PC/server skew;
  - the 60 s grace only chooses `forming` vs `clock_only`, and `clock_only` is provisional (R2);
  - effect: availability, not integrity. No code change; thresholds unchanged;
  - evidence: `tests/test_lp1_closure_contract.py`, now a gate module;
  - register status stays `mitigated`; resolution by contract awaits the user's decision.
- **§12 table:** its L-P2 cell "Unresolved (no T5/T6 prefix harness)" is historical. The harness exists (§18), and L-P2 is `by_design`.
- **Harness scope:** M15 scenarios were added (`m15_midweek`, `m15_after_weekend`), so the gate now covers M15.
- **H4 role for M15:** analysed there (§4). Option B (per-strategy `context` role) is recommended and pending approval. Under contract v1, H4 stays context only (§19).
