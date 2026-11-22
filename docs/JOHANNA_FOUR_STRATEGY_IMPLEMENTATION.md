# Johanna — Four-Strategy Implementation (2026-11-21)

**Status:** IMPLEMENTED (source) and TESTED on synthetic data. **Not empirically validated. Not deployed:** a user-controlled backend restart is needed to serve it.

**Verification corrections D-1 to D-4 (2026-11-22)** are applied; see §9.

Strategies 2–4 run on **provisional, unvalidated parameters**. Execution remains disabled, the shadow scheduler is untouched (OFF), and production `COST_TERMS` stays empty, so every Phase 4 proposal is still `UNVERIFIED`.

## 1. Architecture

```
snapshot → T1–T4 (unchanged) → T5 → T6 (unchanged output)
                                   │ hands over its own candles, features, market conditions
                                   ▼
        analysis/strategy_context.build_context  (one shared, validated context)
           ├─ trend_continuation   (mapped from the T6 opportunity; not recomputed)
           ├─ breakout_retest      (analysis/strategy_breakout.py)
           ├─ range_reversal       (analysis/strategy_range.py)
           └─ liquidity_sweep_reversal (analysis/strategy_sweep.py)
                                   ▼  all four, always, independent results
        strategy_coordination.coordinate  (agreement, conflict, duplicates, ranking, restrictions)
                                   ▼
   envelope["strategies"] = {status, suite, coordination}  → journal evidence, API, frontend
                                   ▼ (on a risk request, per strategy)
        Phase 4 (risk_engine, unchanged policy) builds the selected strategy's candidate
```

- **Same market for every strategy:** `decision._evaluate` hands its own candles, features and market-condition objects to the analysis capture, through `sink`. The T6 result is byte-identical; a test proves it.
- **Common contract:** `analysis/strategy_contract.result` (spec §C). Every result has a stable `strategy_id` and `strategy_version`, `parameter_set`/`parameter_status`, `setup_status` (`qualified` / `not_qualified` / `not_applicable` / `not_evaluable`), `applicability`, `direction`, `market_context`, `evidence` (every check with result, observed, threshold and time), `events`, `structure_reference`, `selected_level`, `level_check`, `reason_codes`, `cautions`, `limitations`, `annotations` and `summary`.
- **Vocabulary:** signal-free (spec §A.2.8; the banned-word test covers the suite and the coordination). Spec codes containing banned words were renamed:

  | Spec code | Implemented as |
  |---|---|
  | `*_no_structural_target` | `*_no_selected_level` |
  | `ls_no_reentry` | `ls_no_reclaim` |

## 2. What each strategy detects

| Strategy | Detects and evaluates | Structure reference | Selected level |
|---|---|---|---|
| Trend continuation (decision v2) | TC1–TC6, V1/V2, unchanged | `L_last` / `H_last` (as Phase 4) | TC6 level |
| Breakout and retest | Established level (confirmed before the window) → accepted break (shared classifier) → retest within tolerance and window → hold (no close back inside) → confirmation (close beyond the retest extreme, recent) | Retest extreme | Next opposing level, shared contract, clearance 1.0 ATR |
| Range reversal | Regime `ranging` + qualifying support and resistance bounding the close → width ≥ 3 ATR → not broken (no close ≥ 0.25 ATR beyond either edge in 10 candles) → reaction at a boundary (touch + close back inside, close vs open) → confirmation (close beyond the reaction candle's extreme) | Reaction extreme | Opposite boundary, shared contract |
| Liquidity sweep and reversal | Reference extreme (equal-extreme cluster of ≥ 2 pivots or the last confirmed swing, as they stood when the window opened) → rejected breach (shared classifier) → penetration 0.1–1.5 ATR → reclaim not lost → confirmation (close beyond the sweep candle's opposite extreme). Events are chronological: initial breach, furthest penetration (when on another candle), reclaim, confirmation (D-3) | **Sweep extreme** (RQ-LS-6) | Next opposing level, shared contract, clearance 1.0 ATR |

**Not applicable:**
- Range reversal outside `ranging` (with the reason).
- Trend continuation's `applicability` says whether the regime is trending, while its status stays exactly T6's.

**Not evaluable:**
- the T6 gate refused (R1);
- a provisional window (R2);
- levels untrusted or unavailable, ATR missing or regime undetermined;
- a needed candle not `tick_observed`.

A not-evaluable result is never a rejection of the market and never a candidate.

**Breakout versus sweep (RQ-LS-3):** one shared classifier (`strategy_context.classify_breach`), with one set of settings used by both strategies, labels each breach as an accepted break, a rejected breach, pending (reclaim window not complete) or none. One event can never qualify for both strategies (tested).

## 3. Coordinated assessment (`strategy_coordination.py`)

- **Records are preserved:** the coordination reads the four results and never changes them (tested: input unchanged).
- **Agreement:** same direction means agreeing; both directions means conflicting. **RQ-X-2 interim rule:** both are surfaced and no preference is made.
- **Duplicates (RQ-X-3):** symbol | timeframe | direction | as-of | selected-level edges. Records are kept, and equal duplicates are reported as tied.
- **Overlap:** same-direction candidates are correlated exposure on one shared risk budget, so at most one goes forward and the others are deferred with a reason. Phase 4 enforces this (D-1, §4).
- **Ranking (deterministic, explicit):**
  1. the estimated structural ratio meets the Phase 4 minimum;
  2. the higher ratio;
  3. fewer cautions.

  A remaining tie means **no preference**. Strategy identity is never a tie-breaker, and there is no voting.
- **Estimate:** Phase 4's conventions (reference ± 0.25 ATR buffer, level near edge, from the last close) before spread, costs and tick rounding. It decides nothing.
- **Restrictions:** data quality (the T6 gate) and the production cost gate (empty, so every proposal is UNVERIFIED).
- **Final states:** `NOT_EVALUABLE`, `NO_CANDIDATE`, `CONFLICT_NO_PREFERENCE`, `CANDIDATES_TIED`, `BELOW_ESTIMATED_MINIMUM` and `CANDIDATE_FOR_PHASE4_REVIEW`. All are non-actionable.

## 4. Phase 4 integration (`risk_engine`, `RISK_ENGINE_VERSION` 7)

- **Strategy selection:** `GET /api/risk/proposal?symbol=…&timeframe=…&strategy=<id>` (default `trend_continuation`). An unknown strategy gets 400.
- **Construction:** `plan_trade` constructs the selected strategy's qualified candidate with the **same** code. Entry is at bid/ask. The stop uses the candidate's structure reference ± `stop_buffer_atr` × ATR, tick-rounded away. The take-profit is the selected level's near edge, revalidated by the shared contract against the executable price. Then come gross 1:2, the cost gate (net 1:2, verified costs only), sizing, margin, the daily limit and the final recheck. **No separate or weaker engine exists.**
- **Coordinator authorisation (D-1 engine v6, H-1 engine v7):** a strategy is constructed only when it is the coordinator-authorised candidate: final state `CANDIDATE_FOR_PHASE4_REVIEW` **and** `preferred` equal to the requested strategy.
  - The **engine itself** recomputes the coordination from the analysis's suite (`risk_engine._recompute_coordination`), so no caller (service, shadow or direct Python) can supply a coordination that is trusted. A missing supplied coordination, or one whose final state or preferred candidate differs from the recomputation, fails closed; so does a malformed suite.
  - A suite that is unavailable, or comes from another snapshot or candle, fails closed for every strategy, trend continuation included.
  - Deferred, tied, below-minimum, `NO_CANDIDATE` and `NOT_EVALUABLE` give `data/strategy_authorisation` failed, with the coordinator's own reason. `CONFLICT_NO_PREFERENCE` gives `data/strategy_conflict` failed, for every strategy.
  - **Where the decision is recorded:** the API response carries `strategy_authorisation` (strategy, authorised, coordinator state, preferred, check, reason). The journal's risk evidence stores the same block; it contains no account amounts.
  - **No bypass:** supplying `?strategy=` cannot select a non-authorised candidate, and an unknown strategy is still a 400.
  - **No uncoordinated path (H-1):** an analysis without a strategy suite is refused for every strategy, trend continuation included. The former legacy trend-continuation path is closed.
  - **Unchanged:** the ranking criteria, and the cost, sizing, margin, rounding, 1:2 and daily safeguards.
- **Trend continuation:** its path is otherwise unchanged (all existing risk tests pass).
- **Shadow evaluation** still assesses trend continuation only (unchanged; the scheduler is OFF).

## 5. Journal

**What is stored:** `decision.t6_evidence.strategies` holds each strategy's full record and the coordination: final state, reasons, candidates, agreement, preferred, deferred, duplicates and ranking.

**Identity:** the decision fingerprint also covers each strategy's status, direction and reason codes and the coordination's final state, so a changed strategy conclusion is a new decision. Envelopes without the suite keep exactly the previous evidence and fingerprint (tested).

No schema change: the evidence column is JSON. The tamper-evident audit chain is unchanged.

## 6. Frontend

- **Charts page, market analysis panel:** a **Four strategies** section with one card per strategy (status, applicability, direction, structure reference, selected level, reason codes, relation to the other candidates, parameter status, cautions and all conditions) and a **Coordinated assessment** box, which states that it does not replace the individual results.
- **Strategy filter:** a separate **Strategy** select next to **Annotations** (All strategies / one strategy). It is stored separately (`johanna.chart.strategyFilter.v1`) and **never changes the annotation tickboxes** or their stored preferences (tested).
- **Visibility rule:** a layer is drawn when its tickbox is on **and** the filter allows it.

  | Layer | Associated with |
  |---|---|
  | EMAs, pullback window, TC3/TC4/TC5 markers | Trend continuation |
  | Swings and support/resistance zones | All four strategies |
  | Decision pivots | Trend continuation, liquidity sweep |
  | Status label, last analysed candle | Market-wide context, always visible |

  "All strategies" is exactly the previous behaviour.
- **Strategy evidence layer:** zones, lines, markers and regions from each result's `annotations`. Each is validated (finite prices, exact in-window candle times, suite snapshot and as-of equal to the analysis), drawn dashed in its strategy's colour and labelled with its tag (TC/BR/RR/LS). Invalid items are skipped with a reason, and an envelope without a suite draws nothing extra.

## 7. Parameters

All the BR, RR and LS values are recorded in `analysis/strategy_params.PARAMETER_REGISTER`, each with its rationale and the alternatives considered. All are `PROVISIONAL_UNVALIDATED` (`strategies-provisional-2026-11-21`).

**Explicit provisional resolutions:**
- **RQ-LS-6:** the sweep extreme is the reference; the Phase 4 methodology is unchanged.
- **RQ-LS-3:** the shared breach classifier.
- **RQ-X-2:** the interim conflict rule.
- **RQ-X-3:** the duplicate key.
- **RQ-BR-5:** regime recorded, not gating.
- **RQ-RR-1:** the `ranging` regime plus boundaries.

**Trend continuation thresholds are unchanged.** TC4 review: the "12 of 14" failures were `fail` results, not `unavailable`, so they are not a data issue. They come from the absolute ±0.25 ATR band around EMA20, which rejects pullbacks piercing EMA20 more deeply. That is a definitional choice, and the sample (14 setups, mostly request-time polling of one pair and timeframe) cannot justify loosening it. It stays unchanged pending historical evidence (`JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md` §B).

## 8. Limitations

- **Single timeframe:** no higher-timeframe confirmation exists, and none is claimed.
- **Not empirically validated:** no historical or out-of-sample evaluation, so frequencies are unknown. Synthetic tests only show the code follows the rules.
- **Events at the window edge:** they depend on the 661-candle window. A break older than the search window is not tracked.
- **Range reversal:** cost viability cannot be checked while cost evidence is empty; Phase 4's net check remains the final word.

## 9. Verification corrections (2026-11-22)

| Defect | Correction |
|---|---|
| **D-1** Phase 4 enforced only the conflict state | Coordinator authorisation enforced by `risk_engine._coordination_blocks`, on a coordination recomputed by `RiskService` (§4) |
| **D-2** Levels at an event were today's clusters filtered by confirmation time, so a later pivot could regroup earlier ones | `strategy_context.levels_at(ctx, side, moment)`: T5's own `cluster_levels` over the pivots confirmed by `moment`, tolerance = T5 multiple × ATR of the last candle closed by `moment`. Breakout and sweep (equal extremes and last swing via `last_swing_at`) use it. Invalid pivot records or an unknown ATR fail closed (`*_input_unavailable`). `level_before` is kept only as a diagnostic |
| **D-3** The sweep event was stamped at the furthest-extreme candle, which can come after the reclaim (sweep 07:00 after reclaim 06:00) | The `sweep` event is the initial breach, carrying `breach`, `extreme` and `extreme_t`. A separate `furthest_penetration` event appears when that is on another candle. Events are sorted chronologically. Evidence (`LS2_sweep.t` and `extreme_t`) and annotations (`breach` and `sweep` markers) use the same values. The structure reference stays the furthest extreme. No threshold changed |
| **D-4** There was no explicit historical evaluation time | `strategy_context.context_at(ctx, moment, market=None)` gives the context as it stood at a candle close: candles closed and pivots confirmed by then, levels via `levels_at`, last swings, price and ATR then. At an earlier close the T6 market-condition states for that candle are **required** (`historical_market(t6_result)`, stamped with its `as_of_utc`). Missing, incomplete or wrongly stamped states make every strategy not evaluable; current states are reused only at the context's own decision candle (H-2). A time that is not a candle close fails closed |

**Tests:** `tests/test_strategy_causality.py` (D-2, D-3, D-4), the D-1 cases in `tests/test_strategy_integration.py`, and the API bypass case in `tests/test_risk_api.py`. All are synthetic; nothing is integrated into replay.

**Fixture note:** strategy fixture levels now span at most T5's tolerance (0.25 ATR), as T5 itself guarantees, and expose their pivots as swings. The edges each scenario uses are unchanged.

## 10. Hardening review (2026-11-22)

- **H-1:** the legacy proposal path is closed. Every proposal needs a valid suite and a coordination recomputed inside the engine (engine v7).
- **H-2:** historical evaluation requires T6 states for that candle; current states are never reused for an earlier one.
- **H-3 (applied 2026-11-22, approved remedy):** the Wilder ATR depends on the window start through its seed.
  - **How large:** the difference is bounded by the seed weight (13/14)^(i−14). It is about 1% at T5's convergence point (index 77) and below floating-point resolution at the end of a 661-candle window.
  - **Why it mattered:** an unconverged event candle could change level membership, and so breakout or sweep qualification.
  - **Safeguard:** `strategy_context.window_candles` now keeps a candle's ATR only when it is valid under T6's own per-candle rule. That rule is `features.atr_validity`, the single shared definition, which T6's features also use and which calls `features.value_validity`: present, finite, converged, positive.
  - **Effect:** an invalid or unconverged event-time ATR means no levels are reconstructed, the breach window is unusable, and the strategy is `not_evaluable`.
  - **Unchanged:** converged values and decision-time results (byte-identical suite, tested). ATR period, initialisation, T5/T6 calculations, clustering tolerance and strategy thresholds are unchanged.

## 11. Historical evaluation protocol (approved 2026-11-22)

For any future historical evaluation of the strategies (no replay has been run; nothing here is empirical validation):

1. **Own window per candle.** Each evaluated candle T is the **decision candle of its own 661-candle input window ending at T**. This is the production shape: the replay framework already builds one window per candle (`JOHANNA_HISTORICAL_REPLAY_FRAMEWORK.md` §2, §4).
2. **No early-candle substitutes.** Early candles inside a longer window (`context_at` at an earlier close) are **not** substitutes for decision-time evaluation. `context_at` exists for causality and prefix-invariance tests.
3. **T6 states for T.** The T6 market-condition states for T are required, stamped with T's own `as_of_utc` (`strategy_context.historical_market(t6_result_at_T)`). Current or later states are never reused.
4. **Fail closed.** Missing historical states, unconverged or invalid ATR, unreconstructable levels or non-observed candles keep failing closed (`not_evaluable`). They are never treated as a rejection of the market or as a candidate.

