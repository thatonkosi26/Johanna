# Johanna — Four-Strategy Implementation (2026-11-21)

**Status:** IMPLEMENTED (source) and TESTED on synthetic data. **Not empirically validated. Not deployed:** a user-controlled backend restart is needed to serve it.

**Verification corrections D-1 to D-4 (2026-11-22)** are applied; see §9.

**Phase 1 architecture foundation (roadmap Days 1–6, 2026-11-25 to 2026-11-26):** the shared interface and registry, the typed candidate, identifiers, the read-only context, the per-strategy decision records, the central autonomy policy, trend-continuation integration, and the activation policy with persisted T4/TC6 evidence. These are IMPLEMENTED (source) and TESTED (synthetic); see §12. **None of it is deployed**: the running backend predates it.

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
| Range reversal | Regime `ranging` + qualifying support and resistance bounding the close (**v2, 2026-12-01:** boundaries as known at the reaction candle's close, `levels_at`; L-P3 correction, see `docs/phase2-multi-timeframe-interface-design.md` §18.12) → width ≥ 3 ATR → not broken (no close ≥ 0.25 ATR beyond either edge in 10 candles) → reaction at a boundary (touch + close back inside, close vs open) → confirmation (close beyond the reaction candle's extreme). **ATR timing (v3):** boundary clustering and the RR5 touch tolerance use the ATR known at the reaction close (event time), with no fallback; width and break use the decision candle's ATR (design doc §18.13–§18.14; v2's touch tolerance used the decision candle's ATR) | Reaction extreme | Opposite boundary, shared contract |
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

- **Single timeframe:** no higher-timeframe confirmation exists, and none is claimed. Since Phase 2 Day 3 (2026-11-29), a reusable HTF context layer exists in source (`analysis/timeframes.py`; `docs/phase2-multi-timeframe-interface-design.md` §16). No strategy declares a requirement, so this limitation still holds in behaviour.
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

## 12. Phase 1 architecture foundation (roadmap Days 1–6)

**Status:** IMPLEMENTED (source), TESTED (synthetic data; full suites on Python 3.13.3 and 3.11.8). **Not empirically validated. Not deployed:** the running backend (started 2026-11-24 12:58 UTC) serves the code from before these changes.

### 12.1 Evaluation pipeline

```
T6 result + T6 / analysis capture
        ▼
strategy_context.build_context ── one frozen, deep-frozen StrategyContext per cycle
        │                         context_id (market content) + context_integrity (complete)
        ▼
strategies.evaluate_strategies ── for each id in STRATEGY_IDS (each exactly once):
        │     strategy_interface.evaluate_strategy(id, ctx, own copy of inputs.t6_result)
        │        REGISTRY lookup → the strategy's own module → complete() → validate_result()
        │        a contract violation becomes not_evaluable + contract_violation (fail closed)
        │        an exception becomes that strategy's not_evaluable + <prefix>evaluation_error
        │        (Phase 3 Day 1); the other strategies are unaffected
        │     after EACH strategy: context_integrity unchanged, or the whole cycle fails
        │     (ContractError naming the strategy)
        ▼
strategy_coordination.coordinate ── reads the four results, never changes them
        ▼
envelope["strategies"] → decision_journal.analysis_record
        ├─ t6_evidence.strategies.results: one validated decision record per strategy
        ├─ t6_evidence.t4_evidence / tc6_evidence: activation evidence (Day 6)
        ▼
activation.assess_activation (read path; decides, gates nothing)
autonomy.decide_execution (always denied)
```

### 12.2 Shared strategy interface, registry and candidate contract (Day 2)

- **Registry:** `analysis/strategy_interface.REGISTRY` is read-only and holds the four strategies in `STRATEGY_IDS` order: `trend_continuation`, `breakout_retest`, `range_reversal`, `liquidity_sweep_reversal`.
  - Each `StrategySpec` records the strategy's identity and version, its parameter set and status, its reason-code vocabulary, its invalidation codes and conditions, and its dependencies.
  - An unknown id raises `UnknownStrategyError`.
- **Entry point:** `evaluate_strategy(strategy_id, ctx, inputs)` calls the strategy's own module and then **completes** the contract. Completion adds:
  - identity and versions;
  - the `market_context_ref`;
  - timestamps, data quality and dependencies;
  - the invalidation block;
  - `evaluation_id`;
  - for a qualified result only, the typed candidate.

  It then **validates** the result (`validate_result`). A result that breaks the contract is never passed on as it is: it becomes `not_evaluable` with `contract_violation` and the violations listed.
- **Failure boundary (Phase 3 Day 1, 2026-12-03):** an exception raised by a strategy, or a non-dict result, becomes that strategy's own `not_evaluable` result with `<prefix>evaluation_error` (`tc_`, `br_`, `rr_`, `ls_`). The exception type and message go in `summary`. The other three strategies are evaluated and kept unchanged. This adds no new status and no record field. Each strategy also receives its own deep copy of the T6 result. See `docs/JOHANNA_PHASE3_DAY1_ORCHESTRATION.md`.
- **Candidate:** a frozen dataclass `Candidate`, checked by `validate_candidate`. It exists only on a `qualified` result. A candidate is a *candidate for coordination*, never a trade.
- **Versions:** `INTERFACE_VERSION = 1`, `CONTRACT_VERSION = 1`. `strategy_ref` is `<strategy_id>@v<strategy_version>`.
  - Trend continuation is `trend_continuation@v2`, its version being the T6 decision version.
  - Strategies 2–4 carry their own module versions.
    - `breakout_retest@v1`.
    - `range_reversal@v3`, since 2026-12-02: v2's L-P3 boundaries, plus RR5's touch tolerance taken from the ATR known at the reaction candle's close, failing closed without it. Source only; see design doc §18.14. Independently reviewed and accepted (2026-12-03, §18.15); most likely loaded by the backend the user restarted at 2026-12-03 08:22:19 UTC (inferred from file times; `docs/JOHANNA_M15_IMPLEMENTATION.md` §E.1).
    - `range_reversal@v2` (2026-12-01): the L-P3 correction, `corrected_pending_review`; design doc §18.12–§18.13. It was loaded by a running backend on 2026-12-02 at 17:41:36 UTC, so v2 records may exist (not inspected). v2 remains reproducible with `evaluate(..., version=2)`.
    - Records keep the version that wrote them (`range_reversal@v1`, `@v2` or `@v3`).
    - `liquidity_sweep_reversal@v1`.
  - **M15 (2026-12-03):** all four run unchanged on an M15 context; no version changed, because no decision rule changed. The timeframe is part of the context and the records. H4 is context only. See `docs/JOHANNA_M15_IMPLEMENTATION.md`.
- **Identifiers** are deterministic content hashes. They use no counter, clock or random value.
  - `parameter_fingerprint`: the hash of the parameter values used.
  - `context_id`: see §12.3.
  - `evaluation_id`: `eval-` + a hash of the strategy ref, the parameters and the context id.
  - `candidate_id`: `cand-` + a hash of the strategy ref, parameters, market, candle, direction, structure reference, selected level and context id.
  - `record_id`: `rec-` + a hash of the decision record.
- **Status vocabulary** (spec §C):
  - `qualified`: the rules are met on trusted inputs;
  - `not_qualified`: evaluated, the rules are not met;
  - `not_applicable`: the market is not the kind the strategy addresses; this is not a failure;
  - `not_evaluable`: inputs are missing or untrusted; this is **not a rejection of the market** and never a candidate.

### 12.3 Shared market context, identity and integrity (Days 2–3)

- **One context per cycle.** `StrategyContext` is a frozen dataclass, and every nested container is deep-frozen (`FrozenMap`, tuples).
  - Its provenance comes from the T6 result, and `CONTEXT_VERSION = 1`.
  - All four strategies read the same object, and a strategy cannot substitute its own context (`_foreign_context`).
- **Market-content identity:** `context_id` is a SHA-256 over the context's market content.
  - It covers every candle, each candle's `open_t` included, plus ATR values, levels, swings, states and market provenance.
  - It excludes `RUNTIME_PROVENANCE_FIELDS` (`snapshot_id`, `evaluated_at_utc`), and T6's provenance checks are reduced to their outcomes.
  - So the same market gives the same id whichever snapshot or evaluation time produced it.
  - The runtime provenance is kept in `market_context_ref` and in every record.
- **Integrity:** `context_integrity` is a SHA-256 over the **complete** context, runtime provenance and every `open_t` included.
  - `evaluate_strategies` computes it before the four evaluations and checks it afterwards; any change fails the whole cycle.
  - It is a tamper check, not an identifier.

### 12.4 Per-strategy decision records (Day 3)

- `analysis/strategy_records.decision_record(result)` builds one record per strategy per evaluation, for every status, rejections and not-evaluable results included.
  - It follows the 35-field `RECORD_SCHEMA` (`DECISION_RECORD_VERSION = 1`).
  - Its `record_id` is a content hash, so an altered record no longer validates.
- `decision_records(suite)` refuses a suite in which a result sits under another strategy's key, or in which the four records do not share one context.
- **Journal:** `decision.t6_evidence.strategies.results` holds the four records. A result that breaks the contract is still journalled in its legacy form, flagged with `record_error` and `records_valid: false`; it is never dropped or merged.
- **Not done:** records live inside the evidence JSON. Per-strategy rows would need a migration, and none was made.

### 12.5 Coordination (unchanged by Phase 1)

§3 still applies.
- The coordinator reads the four independent results and changes none of them.
- **Agreement:** qualified results in one direction agree; results in both directions conflict.
- **Conflict:** `CONFLICT_NO_PREFERENCE` under interim rule RQ-X-2; no candidate is preferred.
- **Duplicates:** keyed by market, candle, direction and selected-level edges; every record is kept.
- **Overlap:** same-direction candidates are correlated exposure on one risk budget; at most one goes forward, and the others are deferred with a reason.
- **Ranking:** explicit and deterministic.
- **No voting, no hard-coded strategy priority:** strategy identity is never a tie-breaker, and a remaining tie is `CANDIDATES_TIED`.

**Three different "no" layers.** None of them is a trade or a permission:

| Layer | Value | Meaning |
|---|---|---|
| T6 outcome | `NO_TRADE` | T6 refused the window or the market state (R1–R5); the setup was not assessed as a trade |
| Strategy status | `not_applicable` | The strategy does not address this market (e.g. range reversal outside `ranging`) |
| Strategy status | `not_evaluable` | The strategy could not be assessed (inputs missing or untrusted, refused window, contract violation) |
| Coordination | `NOT_EVALUABLE` | The shared context is unavailable, so no strategy was evaluable |
| Coordination | `NO_CANDIDATE` | Evaluated, and no strategy qualified |

**Downstream integration of strategies 2–4 is partial:**
- Phase 4 can construct any strategy's candidate only when the coordinator authorises it (§4).
- Shadow evaluation assesses trend continuation only.
- The activation policy (§12.8) defines requirements for trend continuation only.
- No strategy is validated.

### 12.6 Central autonomy and permission policy (Day 4)

- **Module:** `src/johanna/autonomy.py` is the single source of truth for execution permission.
  - `EXECUTION_POLICY_STATE = DISABLED` is hard-set, and `KNOWN_POLICY_STATES = {DISABLED}`. No enabling state exists.
  - `decide_execution(...)` returns `permitted=False` in every case. It fails closed on missing, invalid, contradictory or unknown inputs.
  - A complete, consistent authorisation is still `authorisation_not_honoured_while_disabled`.
- **The five decisions are kept apart.** None implies the next:

  | Decision | Where | Grants execution? |
  |---|---|---|
  | Strategy qualified | `strategy_interface` | No: `strategy_qualification_is_not_permission` |
  | Activation eligible | `activation` (Day 6) | No: its decision embeds the autonomy decision and reports `execution_permitted: false` |
  | Coordinator review eligible (`CANDIDATE_FOR_PHASE4_REVIEW`) | `strategy_coordination` | No: `coordinator_recommendation_is_not_permission` |
  | Phase 4 risk approval (`APPROVED_FOR_MANUAL_REVIEW`) | `risk_engine` | No: `risk_approval_is_not_permission` |
  | Execution permitted | `autonomy` only | **Never** in this version |

- **Enforcement points:**
  - **Boundary:** `domain/execution.DisabledExecutionService.submit` calls `require_execution_permission` first and raises `ExecutionPermissionRefused`, whatever it is passed.
  - **Composition root:** `application` calls `verify_services`, so only a refusing, disabled `broker_execution` service can be registered.
  - **Configuration:** `config` calls `refuse_configured_execution`, so `execution_enabled = true` is refused.
  - **Status and readiness:** `application` status, `operations` readiness and the Phase 4 API response report the policy (`policy_status` / `decide_execution`).
- **Preferences and modes:**
  - The preferences `operating_mode: autonomous` and `autonomous_execution_enabled` can only add denial reasons.
  - Shadow mode is `shadow_mode_never_executes`.
- **Limitation:** the permission decision is not journalled.

### 12.7 Trend-continuation integration (Day 5)

- Trend continuation runs **only** through the shared interface: `strategy_trend.evaluate` is called via `REGISTRY` and `evaluate_strategy`.
- Its result is mapped from the unchanged T6 opportunity (TC1–TC6, V1/V2, TC6 level) and never recomputed.
- **Version:** `trend_continuation@v2` (`DECISION_VERSION = 2`), recorded on the result, the candidate, the decision record and the journalled record. Parameter set `t6-decision-parameters-r2.5`, `EXPERIMENTAL_UNVALIDATED`.
- **Behaviour pinned:**
  - `tests/test_trend_integration.py` and `tests/fixtures/tc_regression_baseline_2026-11-26.json`: 17 synthetic scenarios, an exact per-interpreter baseline and a cross-version decision view.
  - Authentic pre-Day-2 live outputs: 186 of 186 reproduced, the only difference the documented `parameter_set` label (`null` → `t6-decision-parameters-r2.5`).
- **Known limitation (preserved):** a T6 check that is unavailable or not applicable, with no veto, gives `not_qualified` with no reason code (`REASON_CODES_REQUIRED = False`). Such a result is never qualified. Changing it is a T6 decision-semantics change.
- **Not authentically observed:** a historical qualified result, V1, TC5 and R5 outcomes, and the unavailable-check case are covered by synthetic tests only.

### 12.8 Activation policy and T4/TC6 evidence (Day 6)

- **Evidence** (`src/johanna/activation_evidence.py`, `EVIDENCE_VERSION = 1`):
  - `analysis_record` adds two keys to `decision.t6_evidence`.
    - `t4_evidence`: the T4 verdict state, reason codes in T4's order with severities, dimension statuses, window bounds and version, T4 snapshot and evaluation time.
    - `tc6_evidence`: T6's `TC6_clearance` result, `evidence_id`, distance in ATR, threshold, the selected-level summary, `opposing_level_check`, the nearest non-qualifying level and price-in-zone.
  - Each key carries a `binding`: market, candle, snapshot, T6 evaluation time and rule, decision version, shared `context_id`.
  - TC6 is also bound to the trend-continuation evaluation (`strategy_ref`, `evaluation_id`, `record_id`).
  - Each key is sealed with a SHA-256 `digest`.
  - Evidence the evaluation did not produce is recorded as `not_produced` with the pipeline's own reason.
  - Evidence absent from the envelope is never reconstructed: nothing is written for it.
  - The keys are **not** in the decision fingerprint, so decision identity and deduplication are unchanged.
  - There is no schema change or migration; earlier rows have neither key.
- **Retrieval:**
  - `DecisionJournal.get` and `GET /api/journal/decisions/{id}` return the evidence.
  - `get` also returns the row's `snapshot_id`.
  - `validate_evidence` checks the schema and the seal.
- **Policy** (`src/johanna/activation.py`): `assess_activation(journal, decision_id)` and `decide_activation(detail, now=…)` return one of three outcomes.
  - **`eligible`:** valid, current and consistent evidence, and the strategy is qualified.
  - **`not_eligible`:** valid evidence that does not support activation (`strategy_not_qualified`, `t4_window_not_accepted`, `tc6_failed`, `tc6_not_applicable`).
  - **`blocked`:** evidence missing, unavailable, invalid, unverifiable, mismatched, of invalid provenance, contradictory or stale, or the decision cannot be retrieved. Any blocking finding forces `blocked`.
  - Only trend continuation has defined requirements (T4 and TC6); strategies 2–4 are `blocked` with `activation_requirements_undefined`.
  - **Currency:** not superseded, and before the next candle closes (`as_of + 2 × timeframe`).
- **Boundary:**
  - The policy writes nothing and gates nothing: no coordinator, Phase 4, strategy, scheduler or autonomy code consults it (test-enforced).
  - Every decision reports `execution_permitted: false`.

### 12.9 Tests

`tests/test_strategy_interface.py`, `test_strategy_identity.py`, `test_strategy_records.py`, `test_autonomy_policy.py`, `test_trend_integration.py`, `test_activation_policy.py`, together with the existing strategy, coordination, risk and journal suites.


## 13. Phase 3 — integrated four-strategy engine (roadmap 8–23 December 2026; implemented 2026-12-03)

The full record and the acceptance matrix are in `docs/JOHANNA_PHASE3_IMPLEMENTATION.md`. It is **not accepted**: acceptance is the user's decision, and Days 9 and 10 are BLOCKED on Tracker STRAT.

Two source corrections were made. No rule, parameter, version, risk policy or journal identity rule changed.

- **Breakout, unusable breach (Day 3 AC2):**
  - **Before:** a breach whose candle is not `tick_observed` (shared classifier `unusable`) was ignored, and the result became a rejection (`br_break_not_confirmed`).
  - **Now:** it makes the result `not_evaluable` (`br_input_unavailable`). That is the rule already stated in §2 and already followed by the sweep strategy.
  - The live pipeline cannot reach this case, because an accepted T4 window requires every candle to be `tick_observed`. Hand-built and historical contexts can.
  - The breakout version stays 1. The correction aligns the code with the documented rule rather than changing a rule; you may still decide that it warrants a version change.
- **Failure text (O-1, Day 15 AC2):** memory addresses in an exception's text are masked (`0x...`) in the per-strategy failure boundary, so the same failure on the same inputs gives the same summary and record id.

New acceptance suite: `tests/test_phase3_acceptance.py`. It adds labelled examples with exact price mirrors, the regime three-state test, context-once-per-cycle, range-versus-trend through Phase 4, per-instrument comparison, plain-language reasons, journal reproducibility and version presence.
