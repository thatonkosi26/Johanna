# Johanna — Formal Four-Strategy Specification

**Date:** 2026-11-19 · **Type:** research and engineering reference (documentation only)
**Companion documents:** `docs/JOHANNA_STRATEGY_ACCEPTANCE_CRITERIA.md` (measurable acceptance requirements) · `docs/JOHANNA_STRATEGY_RESEARCH_REGISTER.md` (open parameters, questions, decisions)
**Authority:** this document defines strategy *intent and structure*. It authorises no implementation, backtest, ML work or parameter change. The current project state is in `docs/JOHANNA_CURRENT_STATUS.md`; the implemented T6 rules are in `docs/t6-market-conditions-design.md` (revision 2.6).

## Status labels used in this document

| Label | Meaning |
|---|---|
| **IMPLEMENTED & TESTED** | In source, covered by automated tests, deployed (running backend) |
| **IMPLEMENTED — NOT ACCEPTED/DEPLOYED** | In source and tested, awaiting final validation, user acceptance and a user-controlled restart |
| **PROPOSED** | Specified intent only; no code exists |
| **RESEARCH QUESTION** | Requires investigation and evidence before any definition |

Trading terms used below ("liquidity", "acceptance", "rejection", "sweep") name **hypotheses about market behaviour**, not measured phenomena. None of them is an empirically validated finding for Johanna's instruments; validating them is the purpose of the evaluation framework (§G).

---

## A. Purpose and architecture

### A.1 Pipeline

```
Market data (MT5, read-only)
  → T0 evidence (sessions/gaps)  → T1 bar quality  → T2 snapshot  → T3 continuity
  → T4 window validation  → T5 indicators & structure
  → independent strategy evaluation   [1 implemented: trend continuation; 2–4 PROPOSED]
  → shared candidate validation       [data quality, provenance, structural-target contract]
  → Phase 4 risk construction         [sole authority]
  → final outcome                     [NO_TRADE / MARKET_CONDITION / candidate → APPROVED_FOR_MANUAL_REVIEW | REJECTED | UNVERIFIED]
```

Today only trend continuation exists, embedded in T6 (`src/johanna/analysis/setups.py`, decision table in `analysis/decision.py`). There is **no strategy-module abstraction yet**: introducing one is part of PROPOSED work (§I) and must not change trend-continuation behaviour.

### A.2 Principles binding every strategy

1. **Independent rules.** Each strategy has its own detection, confirmation, invalidation and rejection rules and its own reason codes. No strategy reads another strategy's verdict.
2. **Common data requirements.** All strategies consume the same validated T4 window and T5 outputs and inherit the same provenance and freshness rules (R1/R2/R5 equivalents). A strategy never evaluates an unaccepted, provisional or untrusted window.
3. **Shared structural-target contract.** Every candidate's take-profit level must pass `johanna.analysis.targets.validate_structural_target` (P6.2b.8; IMPLEMENTED — NOT ACCEPTED/DEPLOYED). No strategy may manufacture a non-structural target (ATR multiple, fixed R, measured move) — this is a standing rule, not an open question.
4. **Phase 4 is the sole risk authority.** Strategies propose a direction, a structural stop reference and a structural target level; Phase 4 alone builds entry, stop-loss, take-profit, size and the verdict, with the unchanged policy (§D).
5. **A qualified candidate is not an approved trade**, and an approved proposal is not an order. Execution is manual only.
6. **Unknown transaction costs are never zero.** Missing cost evidence makes net reward:risk unverified and blocks approval.
7. **No bypass.** No strategy, ranking, ML model or news input may skip, weaken or override any Phase 4 check.
8. **Signal-free analysis output.** T6-level output contains no trading vocabulary (existing rule, `BANNED` words in `tests/test_t6_decision.py`); trade terms appear only from Phase 4 onwards. New strategy outputs follow the same rule.

---

## B. Individual strategy specifications

### B.0 Existing components available to all strategies (IMPLEMENTED & TESTED)

| Component | What it provides | Source |
|---|---|---|
| Confirmed swing pivots | Swing highs/lows with `swing_k = 2`; a pivot is confirmed only after candle `i+k` closes (no look-ahead); pending pivots reported, never used | `analysis/structure.py` (`find_swings`) |
| Swing sequence | `higher_highs_higher_lows`, `lower_highs_lower_lows`, `mixed`, `unavailable` from the last pivots | `analysis/features.py`, `conditions.swing_structure` |
| Support/resistance levels | Clusters of confirmed pivots within `sr_tolerance_atr = 0.25` ATR; raw interval `[low, high]`, `strength` = number of pivots, confirmation timestamps; T5 `trusted` flag | `analysis/structure.py` (`cluster_levels`), `analysis/engine.py` |
| Location | `at_support`, `at_resistance`, `between_levels`, `above_all_resistance`, `below_all_support`, using expanded zones `[low − tol, high + tol]` (context only) | `analysis/conditions.py` (`location`) |
| Trend regime | `trending` (ADX ≥ 25 and slope not flat), `ranging` (ADX ≤ 20 and slope flat, `|slope50| ≤ 0.25` ATR), `transitional`, `undetermined` | `conditions.trend_regime` |
| Directional bias | Four votes; `bullish` / `bearish` / `neutral` / `conflicting` | `conditions.directional_bias` |
| Volatility regime | `low` / `normal` / `high` by ATR percentile (window 100; 25 / 75) | `analysis/volatility.py`, `conditions.volatility` |
| Momentum, trend strength | RSI 30/70 states; ADX ≥ 40 `extended` | `conditions.py` |
| Closure labels | `tick_observed`, `clock_only`, `forming` per candle | `analysis/closure.py` |
| Structural-target contract | Existence, type, finiteness, strength, side, optional ATR clearance | `analysis/targets.py` (P6.2b.8) |
| Phase 4 | Entry, structural SL, TP from the selected level, gross and net 1:2, costs, sizing, margin, daily risk | `risk_engine.py`, `risk_service.py` |

**Not implemented (do not assume):** level *break* detection or a "broken level" state (T5 has no role reversal — design U9); retest tracking; range objects (bounded range with boundaries and reaction counts); equal-high/low detection beyond clustering; sweep/penetration measurement; wick-versus-body rejection evidence; multi-candle event history beyond T6's 5-candle pullback window; strategy identifiers or versions in the journal.

---

### B.1 Strategy 1 — Trend continuation

**Status (updated 2026-11-20):** IMPLEMENTED & TESTED; **decision version 2 (P6.2b.8) DEPLOYED**. The backend running since 2026-11-20 08:21 UTC was started from this source tree, and a production envelope from that backend carries the v2-only `opposing_level_check` (`docs/EURUSD_H4_PHASE4_ASSESSMENT_REVIEW.md`). **Formal user acceptance of P6.2b.8 is still pending.** Validation evidence: `docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md`. Parameters remain experimental (not validated).

1. **Trading hypothesis.** In an established directional trend, a pullback to the short-term mean (EMA20) that holds the medium-term structure (EMA50) tends to be followed by resumption in the trend direction. *Hypothesis; not validated.*
2. **Intended market conditions.** Trend regime `trending`; unanimous directional bias; price and EMA50 on the trend side of EMA200; no opposing complete swing sequence.
3. **BUY setup (implemented rules, thresholds from `DecisionParameters`, experimental).**
   - TC1: ADX14 ≥ 25 and |slope50| > 0.25 ATR (regime `trending`).
   - TC2: bias `bullish` (all four votes).
   - TC3: close > EMA200 and EMA50 > EMA200.
   - TC4: some candle in the last 5 (all `tick_observed`) has |low − EMA20| / ATR ≤ 0.25.
   - TC5: close > EMA20.
   - TC6: nearest qualifying resistance (strength ≥ 2) above the close, passing the shared contract, at ≥ 1.0 ATR from the close. **Decision v1 (deployed): no qualifying resistance passes. Decision v2 (P6.2b.8, not deployed): no qualifying resistance fails.**
   - No veto: V1 (no pullback candle closed below its own EMA50), V2 (swing structure not `lower_highs_lower_lows`).
4. **SELL setup.** Exact mirror (support below the close; `high` vs EMA20; V2 against `higher_highs_higher_lows`).
5. **Required market evidence.** EMA20/50/200, ATR14, ADX14 with ±DI, slope50, RSI14 (caution only), the 5-candle pullback window with per-candle EMA20/EMA50/ATR, trusted T5 levels, swing pivots.
6. **Detection sequence.** Provenance/data (R1–R3) → bias conflict / V2 (R4) → required inputs (R5) → TC1–TC6 and V1/V2 → R7 if 6/6 and no veto, else R6.
7. **Confirmation.** TC5 (close back beyond EMA20) is the only resumption confirmation; no candle-pattern confirmation exists.
8. **Invalidation.** Any TC failure or veto; untrusted or unavailable input; stale/provisional data.
9. **Rejection reasons (existing codes).** Rule ids `R1`–`R6`; check ids `TC1_regime` … `TC6_clearance`; veto ids `V1_ema50_structure_break`, `V2_swing_context_conflict`; TC6 evidence ids `no_resistance_levels`, `no_qualifying_resistance`, `no_qualifying_resistance_above`, `resistance_clearance_insufficient`, `resistance_level_invalid` (v2), `resistance_clearance_sufficient` (and support mirrors); TC6 `opposing_level_check.code` (v2).
10. **Structural target.** The TC6 selected level. v2: must pass `validate_structural_target` with the close as reference and the 1.0 ATR clearance; Phase 4 revalidates it independently against the executable entry and rejects with `construction/target_structure` or `construction/target_direction`. **TC6 clearance is not reward:risk**: a TC6 pass does not establish 1:2 (gross or net); only Phase 4 decides.
11. **Dependencies.** T1–T5, `conditions.py`, `setups.py`, `decision.py`, `targets.py`, Phase 4, decision journal, shadow evaluation.
12. **Failure modes (observed or plausible).** Observed in production: 2 of 2 R7 candidates rejected for `target_structure` under v1 (the inconsistency v2 resolves); TC1+TC2 failing together in 30 of 45 setups; TC4 failing in 12 of 14 directional setups; `gap_unknown` R1 from peerless continuity. Plausible: late-trend entries; ADX threshold flapping; targets beyond the analysed window invisible to TC6.
13. **Historical evaluation questions.** RQ-TC-1 … RQ-TC-6 (research register).
14. **Forward-shadow requirements.** Shadow scheduler activation (separately approved); record per-window TC results including TC6 evidence ids; Phase 4 outcome distribution; outcome tracking once implemented.
15. **Acceptance before further change.** v2 accepted and deployed; baseline frequencies measured under v2; any threshold change only after historical and out-of-sample evidence and explicit approval. **No threshold change is proposed or approved here.**

**Possible future improvements (PROPOSED, not approved):** journal TC6 evidence ids and T4 reason codes; peer-aware continuity; investigate TC4 window/tolerance and TC1/TC2 co-failure *with evidence*; D1 coverage. The ranked list with validation criteria is `docs/JOHANNA_TREND_CONTINUATION_IMPROVEMENT_REGISTER.md` (diagnosis: `docs/JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md`).

**Non-gating diagnostics (IMPLEMENTED in source 2026-11-20; evidence only).** `johanna.strategy_diagnostics` measures, after T6 decides, the structural feasibility Phase 4's conventions imply (TC-I1: swing reference + `stop_buffer_atr`, TC6 level near edge, estimated gross ratio before spread, costs and tick rounding), plus trend maturity, pullback quality, confirmation timing, volatility, level context and TC1/TC2 overlap. It is attached to the analysis envelope next to the unchanged T6 result (`strategy_diagnostics`), changes no check, rule, candidate or Phase 4 behaviour, and is not stored in the journal. Measurements whose inputs are not in T6 evidence (ADX history, candle open, spread, breach history, higher timeframe) are reported unavailable.

---

### B.2 Strategy 2 — Breakout and retest

**Status:** PROPOSED. No code exists.

1. **Hypothesis.** After price closes beyond an established level and later returns to it, the former boundary may act from the other side (resistance becoming support, and vice versa); a hold at the retest followed by continuation away from the level is the setup. *Hypothesis; not validated.*
2. **Intended conditions.** A trusted, established level (strength threshold: BR-P1) that price has respected before the break; regime `transitional` or `trending` (RESEARCH QUESTION RQ-BR-5).
3. **BUY setup.** Established resistance → a confirmed close above it (BR-P2) → price returns to the level within the retest window (BR-P4) and within the retest tolerance (BR-P3) → evidence of acceptance above (BR-P5) → confirmation of continuation (BR-P6).
4. **SELL setup.** Mirror with support broken downward.
5. **Required evidence.** Existing: trusted T5 levels with strength and timestamps, confirmed pivots, ATR, closure labels. **New (PROPOSED):** break-event detection with the breaking candle's time and close distance; retest detection; acceptance measure; a record that the level was established *before* the break.
6. **Detection sequence.** Data/provenance gates → identify established levels → detect a qualifying break (closed candle, `tick_observed`) → wait for retest within the window → evaluate acceptance and confirmation → select the structural target (next opposing qualifying level beyond the broken level) → shared contract → candidate.
7. **Confirmation.** Definition NOT YET DEFINED (BR-P6); must use closed, `tick_observed` candles only.
8. **Invalidation.** Close back through the broken level beyond the tolerance (failed retest); no retest within the window; the level not established before the break; break candle not `tick_observed`.
9. **Proposed reason codes.** `br_no_established_level`, `br_break_not_confirmed`, `br_false_breakout`, `br_no_retest_in_window`, `br_retest_failed`, `br_no_acceptance`, `br_confirmation_missing`, `br_no_structural_target`, `br_input_unavailable`.
10. **Structural target.** Next qualifying opposing level beyond the broken level, validated by the shared contract; no level → reject (`br_no_structural_target`). Clearance requirement for this strategy: NOT YET DEFINED (BR-P8).
11. **Dependencies.** T5 levels and pivots, closure labels, `targets.py`, Phase 4; new break/retest event logic.
12. **Failure modes.** False breakouts; retests that overshoot the tolerance; ambiguity when several levels lie close together; level "role reversal" not supported by T5 today (U9); window-edge effects.
13. **Historical questions.** RQ-BR-1 … RQ-BR-6.
14. **Forward-shadow.** Record break, retest and rejection events per window; count false-breakout rejections; Phase 4 outcome distribution.
15. **Acceptance before implementation.** Parameters BR-P1…BR-P8 defined with recorded rationale; acceptance criteria (companion document §3) agreed; no change to TC1–TC6 or Phase 4.

---

### B.3 Strategy 3 — Range reversal

**Status:** PROPOSED. No code exists.

1. **Hypothesis.** In a non-trending market bounded by tested support and resistance, price reacting at one boundary may revert towards the other. *Hypothesis; not validated.*
2. **Intended conditions.** Regime `ranging` (existing classification) or a range identified by the new range logic (RQ-RR-1); boundaries each tested a minimum number of times (RR-P3).
3. **BUY setup.** Valid range → price at or into the support boundary → rejection/reversal evidence (RR-P5) → confirmation (RR-P6) → target at the opposite boundary or a qualifying level inside the range.
4. **SELL setup.** Mirror at resistance.
5. **Required evidence.** Existing: regime state, T5 levels, location (`at_support`/`at_resistance`), pivots, ATR, volatility regime. **New (PROPOSED):** a range object (boundaries, width, reaction count, age), reversal evidence, break-invalidation tracking.
6. **Detection sequence.** Data gates → range identification and boundary validation → width and cost viability check → boundary reaction → confirmation → target selection → shared contract → candidate.
7. **Confirmation.** NOT YET DEFINED (RR-P6); closed `tick_observed` candles only.
8. **Invalidation.** A confirmed close beyond a boundary (range broken — this becomes breakout territory, never a reversal); regime change to `trending`; boundary evidence untrusted.
9. **Proposed reason codes.** `rr_no_range`, `rr_boundary_not_validated`, `rr_range_too_narrow`, `rr_cost_not_viable`, `rr_not_at_boundary`, `rr_no_reversal_evidence`, `rr_confirmation_missing`, `rr_range_broken`, `rr_no_structural_target`, `rr_input_unavailable`.
10. **Structural target.** Opposite boundary (near edge) or a qualifying intermediate level, validated by the shared contract.
11. **Dependencies.** `conditions.trend_regime`, T5 levels, location, `targets.py`, Phase 4 (whose net 1:2 check is the final word on whether a narrow range is tradeable).
12. **Failure modes.** Range breakouts during the trade; narrow ranges where spread and costs dominate; boundaries defined by too few reactions; regime flapping near ADX 20.
13. **Historical questions.** RQ-RR-1 … RQ-RR-6.
14. **Forward-shadow.** Range identification rate, boundary reactions, break invalidations, cost-viability rejections, Phase 4 outcomes.
15. **Acceptance before implementation.** RR-P1…RR-P7 defined; the cost-viability pre-check (`rr_cost_not_viable`) must never replace or relax Phase 4's net check — it may only reject earlier.

---

### B.4 Strategy 4 — Liquidity sweep and reversal

**Status:** PROPOSED. No code exists.

1. **Hypothesis.** Price briefly trading beyond a prominent swing extreme or a cluster of equal highs/lows, then closing back inside, may indicate a failed breakout followed by reversal. *Hypothesis ("liquidity" is a narrative label, not a measured quantity); not validated.*
2. **Intended conditions.** A meaningful reference extreme (LS-P1, LS-P2); any regime (RQ-LS-4).
3. **BUY setup.** Meaningful swing low or equal lows → a candle trades below by at least the penetration threshold (LS-P3) → the same or a subsequent candle within the re-entry window (LS-P4) closes back above the level → reversal confirmation (LS-P5) → target at opposing structure.
4. **SELL setup.** Mirror above swing highs or equal highs.
5. **Required evidence.** Existing: confirmed pivots, T5 clusters (approximating equal highs/lows within 0.25 ATR), candle OHLC, closure labels, ATR. **New (PROPOSED):** sweep event detection (penetration depth, close-back time), equal-extreme definition, reversal evidence.
6. **Detection sequence.** Data gates → reference extremes → sweep detection → re-entry/rejection check → reversal confirmation → stop reference beyond the sweep extreme → target selection → shared contract → candidate.
7. **Confirmation.** NOT YET DEFINED (LS-P5).
8. **Invalidation.** Acceptance beyond the swept level (closes beyond it for LS-P6 candles or beyond a distance); no re-entry within the window; reference extreme not meaningful.
9. **Distinguishing a breakout from a failed breakout.** A breakout shows acceptance beyond the level (Strategy 2's domain); a sweep requires a close back inside within the window. The same event must not qualify as both: a bounded decision rule is RQ-LS-3.
10. **Proposed reason codes.** `ls_no_reference_extreme`, `ls_no_sweep`, `ls_penetration_insufficient`, `ls_no_reentry`, `ls_accepted_beyond_level`, `ls_confirmation_missing`, `ls_no_structural_target`, `ls_input_unavailable`.
11. **Structural target.** Opposing qualifying level, shared contract; the stop reference is the sweep extreme (Phase 4 applies its buffer; any change to the stop methodology for this strategy is a RESEARCH QUESTION requiring explicit approval, RQ-LS-6).
12. **Dependencies.** Pivots, T5 clusters, closure labels, `targets.py`, Phase 4.
13. **Failure modes.** Genuine breakouts misread as sweeps; very wide sweep candles giving a distant stop (Phase 4 then rejects on R:R); sparse equal-extreme events.
14. **Historical questions.** RQ-LS-1 … RQ-LS-6. **Forward-shadow:** sweep events, re-entry rates, acceptance invalidations, Phase 4 outcomes.
15. **Acceptance before implementation.** LS-P1…LS-P6 defined; breakout/sweep exclusivity rule agreed with Strategy 2.

---

## C. Common candidate contract (PROPOSED)

A proposed, implementation-independent output for every strategy evaluation. **No database schema or migration is introduced by this document.** Field names follow the existing signal-free rule (no trade vocabulary before Phase 4); the level used as a take-profit is carried as `selected_level`.

| Field | Required | Description | Exists today? |
|---|---|---|---|
| `strategy_id` | required | `trend_continuation`, `breakout_retest`, `range_reversal`, `liquidity_sweep_reversal` | partly (`opportunity.setup = "trend_continuation"`) |
| `strategy_version` | required | Version of the strategy's rule set | no (only global `DECISION_VERSION`) — future |
| `symbol` | required | Requested symbol (e.g. `EURUSD`) plus broker symbol | yes |
| `timeframe` | required | `H1`, `H4`, `D1` | yes |
| `direction` | required | `bullish`, `bearish` or `null` | yes (T6) |
| `market_condition` | required | Reference to the T6 condition summary used | yes (T6) |
| `setup_status` | required | `qualified`, `not_qualified`, `not_evaluable` | yes (T6 opportunity status) |
| `entry_evidence` | required | The checks/events supporting the setup, each with result and evidence id | yes for TC1–TC6 (`checklist`); future for others |
| `structure_reference` | required when qualified | The structural stop reference (pivot or extreme with timestamp) | partly (Phase 4 reads `L_last`/`H_last`; the non-gating `strategy_diagnostics.structural_feasibility.swing_reference` reports it for trend continuation) — future as an explicit field |
| `selected_level` | required when qualified | Structural target level `{low, high, strength, …}` that passed the shared contract | yes (TC6 `selected_level`) |
| `invalidation_reason` | required when not qualified | Strategy reason code(s) | partly (failed checks, vetoes) — future codes for 2–4 |
| `decision_timestamp` | required | Evaluation time and candle `as_of` | yes |
| `data_provenance` | required | Snapshot id, window verdict, closure, trust flags | yes (T6 `inputs`, `gate`) |
| `cautions` | optional | Non-vetoing context | yes (T6) |
| `limitations` | optional | Stated limitations | yes (T6) |
| `research_flags` | optional, future | Parameter values in force, marked experimental | no — future |
| `diagnostics` | optional | Non-gating measurements (feasibility estimate, context); never read by validation or Phase 4 | trend continuation only (`strategy_diagnostics`, envelope level) |

**Rejected setups** are first-class records: every evaluation (qualified or not) is recorded with its `setup_status`, all evaluated checks and the first-failing reason code(s), exactly as T6 decisions are journaled today (decision + observations). Rejections are never silently dropped; a not-evaluable strategy (missing input) is recorded as such, not as a rejection of the market.

---

## D. Shared risk and safety requirements (existing; not proposals)

| Safeguard | Value |
|---|---|
| Per-trade risk | 0.5 % of current equity |
| Daily risk limit | 2 % of min(balance, equity) |
| Minimum reward:risk | 1:2 **net** of commission, swap and slippage (gross ≥ 1:2 prerequisite) |
| Account freshness | Fresh equity required; stale → UNVERIFIED |
| Construction | Structural stop-loss (swing ± 0.25 ATR, tick-rounded away from entry); take-profit at the structural level's near edge (tick-rounded towards entry) |
| Costs | Verified evidence only; unknown costs never zero |
| Broker checks | Money-per-lot agreement, volume step/min/max (rounded down), margin, final budget recheck |
| Execution | Manual only |

These apply identically to every strategy. Strategy-specific stop references (e.g. the sweep extreme) feed the **existing** Phase 4 methodology; changing that methodology is out of scope and requires explicit approval.

---

## E. Strategy interaction and conflict management

- **Independent first.** Initially each strategy is evaluated and recorded independently; no strategy's result influences another's.
- **Same direction.** Two strategies qualifying the same symbol/timeframe/direction on the same candle produce two records; Phase 4 must not size them as independent trades without the duplicate rule below (RQ-X-1).
- **Opposing directions.** Recorded as a conflict; neither is suppressed in the research record. Whether an opposing qualified candidate should block approval is RQ-X-2 (until decided, the conservative interim rule is: surface both, approve neither automatically — still manual-only).
- **Duplicate detection.** A proposed duplicate key: `symbol | timeframe | direction | candle as_of | selected_level` across strategies (RQ-X-3).
- **Overlapping exposure.** Phase 4's daily risk and open-exposure accounting already bound total risk; candidates sharing a stop/target region represent correlated exposure and must not be treated as diversification.
- **No voting, ranking or automatic selection yet.** Combining strategies before each has independent historical and forward evidence would hide which rule set produces value and could compound unvalidated assumptions. Portfolio-level execution mechanisms are out of scope.

---

## F. Research parameter register

Values marked **Experimental** exist in code but are untuned/unvalidated (`DecisionParameters` docstring). No parameter is **Validated** today. Questions and decisions are tracked in the research register under the same ids.

### F.1 Trend continuation

| Id | Parameter | Purpose | Current value | Status | Evidence needed |
|---|---|---|---|---|---|
| TC-P1 | `adx_trend_min` | Trending regime | 25 | Experimental (implemented) | Historical sensitivity, OOS |
| TC-P2 | `flat_slope_atr` | Flat vs trending slope | 0.25 ATR | Experimental | Same |
| TC-P3 | `pullback_lookback` | TC4 window | 5 candles | Experimental | TC4 failure analysis (12/14) |
| TC-P4 | `touch_tolerance_atr` | TC4 tolerance | 0.25 ATR | Experimental | Same |
| TC-P5 | `clearance_atr` | TC6 clearance | 1.0 ATR | Experimental | Relation to Phase 4 pass rate |
| TC-P6 | `min_level_strength` | Qualifying level (shared) | 2 | Experimental | Level reliability study |
| TC-P7 | `require_ema200_alignment` | TC3 | true | Experimental | Ablation study |
| TC-P8 | `swing_k` (T5) | Pivot confirmation | 2 | Approved initial (Phase 2.1), not validated | Pivot stability study |
| TC-P9 | `sr_tolerance_atr` (T5) | Level clustering | 0.25 ATR | Approved initial, not validated | Same |

### F.2 Breakout and retest

| Id | Parameter | Purpose | Current value | Status | Evidence needed |
|---|---|---|---|---|---|
| BR-P1 | Established-level strength | Level quality before break | NOT YET DEFINED | Proposed | Historical break outcomes by strength |
| BR-P2 | Breakout confirmation | Close distance / candle count beyond level | NOT YET DEFINED | Proposed | False-breakout rate study |
| BR-P3 | Retest tolerance | How close a retest must come | NOT YET DEFINED | Proposed | Retest depth distribution |
| BR-P4 | Retest observation window | Max candles to retest | NOT YET DEFINED | Research question | Time-to-retest distribution |
| BR-P5 | Acceptance measure | Evidence of holding beyond | NOT YET DEFINED | Research question | Candidate definitions compared |
| BR-P6 | Continuation confirmation | Resumption evidence | NOT YET DEFINED | Proposed | Ablation |
| BR-P7 | Swing identification | Pivots used | `swing_k = 2` (existing T5) | Reuse proposed | Suitability check |
| BR-P8 | Target clearance | Minimum distance to next level | NOT YET DEFINED | Proposed | Phase 4 pass-rate relation |

### F.3 Range reversal

| Id | Parameter | Purpose | Current value | Status | Evidence needed |
|---|---|---|---|---|---|
| RR-P1 | Range identification | What constitutes a range | NOT YET DEFINED (existing `ranging` regime available) | Research question | Compare regime vs boundary-based definitions |
| RR-P2 | Boundary strength | Level quality | NOT YET DEFINED | Proposed | Reaction reliability |
| RR-P3 | Number of range reactions | Tests per boundary | NOT YET DEFINED | Proposed | Historical study |
| RR-P4 | Minimum range width | Cost and R:R viability | NOT YET DEFINED | Proposed | Cost model + width distribution |
| RR-P5 | Reversal evidence | Rejection at boundary | NOT YET DEFINED | Research question | Definitions compared |
| RR-P6 | Reversal confirmation | Confirmation candle(s) | NOT YET DEFINED | Proposed | Ablation |
| RR-P7 | Range-break invalidation | Close beyond boundary | NOT YET DEFINED | Proposed | Break statistics |

### F.4 Liquidity sweep and reversal

| Id | Parameter | Purpose | Current value | Status | Evidence needed |
|---|---|---|---|---|---|
| LS-P1 | Meaningful swing definition | Which extremes count | NOT YET DEFINED (pivots `swing_k = 2` exist) | Research question | Prominence study |
| LS-P2 | Equal highs/lows tolerance | Equal-extreme cluster | NOT YET DEFINED (T5 clustering at 0.25 ATR exists) | Proposed | Comparison with T5 clusters |
| LS-P3 | Sweep penetration | Minimum/maximum excursion beyond | NOT YET DEFINED | Proposed | Excursion distribution |
| LS-P4 | Re-entry window | Candles to close back inside | NOT YET DEFINED | Proposed | Time distribution |
| LS-P5 | Reversal confirmation | Post-sweep confirmation | NOT YET DEFINED | Research question | Ablation |
| LS-P6 | Acceptance invalidation | Closes beyond = breakout | NOT YET DEFINED | Proposed | Breakout/sweep separation study |

---

## G. Evaluation framework (common to all strategies)

**Metrics:** candidate frequency (per symbol/timeframe/period); qualification rate (qualified / evaluable); Phase 4 pass rate and rejection-reason distribution; win rate; net expectancy (in R, after modelled costs); profit factor; maximum drawdown; average net R; Sharpe ratio (stated with its sampling caveats); cost sensitivity (results under cost scenarios); performance by symbol, timeframe and market condition.

**Method requirements:**
- **Same code** for backtest and live evaluation (no re-implementation).
- **Train/test separation**: parameters chosen on a training period only; untouched test period reported separately.
- **Out-of-sample** and **walk-forward** validation (rolling re-estimation, evaluation on the following unseen segment).
- **Transaction-cost modelling**: spread from data, commission and slippage from approved cost evidence or explicit conservative scenarios; never zero by default.
- **Minimum sample size**: results with too few trades are reported as inconclusive; the minimum is a research question (RQ-G-1), not assumed.
- **No look-ahead / leakage**: only confirmed pivots and closed `tick_observed` candles; level and range definitions use information available at the decision candle; prefix-invariance tests (existing pattern in `tests/test_t6_decision.py`).
- **Forward-shadow evaluation**: closed-candle shadow records compared with backtest expectations before any approval decision.

No performance target is set here and no strategy is claimed to be profitable.

---

## H. Strategy development lifecycle (mandatory)

1. Research and specification (this document; parameters defined in the register).
2. Detection and rejection implementation (offline, behind no live switch).
3. Synthetic and unit testing (companion acceptance criteria).
4. Historical backtesting.
5. Out-of-sample validation (incl. walk-forward).
6. Forward-shadow evaluation (requires separate scheduler approval).
7. Performance review.
8. Explicit user approval for the next stage.

Each stage stops for review. **Passing implementation tests proves only that the code does what the specification says; it establishes nothing about trading effectiveness.**

---

## I. Implementation roadmap (PROPOSED; authorises nothing)

1. Validate and establish the trend-continuation baseline (accept and deploy P6.2b.8; measure v2 frequencies; historical baseline).
2. Develop breakout and retest.
3. Develop range reversal.
4. Develop liquidity sweep and reversal.
5. Evaluate each independently (§G, §H).
6. Only then investigate an ML meta-model or strategy combination (which may only reduce or veto, never create candidates or relax risk).

Prerequisites shared by 2–4: a strategy-module abstraction that leaves trend-continuation output unchanged; strategy id/version in records; a historical backtest harness; observability of reason codes in the journal.

---

## J. Implementation status and blockers (2026-11-20)

> **Update 2026-11-21:** all four strategies are IMPLEMENTED (source) and TESTED on synthetic data in one shared architecture, with a coordinated assessment, journal records, Phase 4 construction for every strategy and frontend visibility (`docs/JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md`).
> - Strategies 2–4 run on **provisional, unvalidated** parameters (`analysis/strategy_params.py`). The BR/RR/LS parameter decisions in §F remain open for approval and evidence.
> - Nothing is empirically validated or deployed. The table below is the 2026-11-20 record.

All four strategies share one path: strategy evaluation → common candidate contract (§C) → the shared structural-target contract (`validate_structural_target`) → Phase 4 (independent revalidation, structural stop, gross and net 1:2, verified costs, sizing, daily limit, margin) → manual review. No strategy may bypass any of these, and no voting, ranking, allocation or ML selection is part of any strategy.

| Strategy | Specification | Acceptance criteria | Executable implementation | Blocker |
|---|---|---|---|---|
| 1. Trend continuation | Complete (§B.1) | `JOHANNA_STRATEGY_ACCEPTANCE_CRITERIA.md` §1–2 | IMPLEMENTED, TESTED, DEPLOYED (decision v2); non-gating diagnostics implemented | Formal acceptance; baseline frequencies (needs replay approval or scheduler evidence) |
| 2. Breakout and retest | Complete as a rule structure (§B.2) | §1, §3 | **BLOCKED** | BR-P1 … BR-P6 and BR-P8 have no approved values (§F.2); the exclusivity rule with strategy 4 (RQ-LS-3) is undecided |
| 3. Range reversal | Complete as a rule structure (§B.3) | §1, §4 | **BLOCKED** | RR-P1 … RR-P7 have no approved values (§F.3); range-width viability depends on verified cost evidence (empty `COST_TERMS`) |
| 4. Liquidity sweep and reversal | Complete as a rule structure (§B.4) | §1, §5 | **BLOCKED** | LS-P1 … LS-P6 have no approved values (§F.4); stop-reference question RQ-LS-6 needs an explicit decision |

**Implementation plan once unblocked (per strategy, in order 2 → 3 → 4):**
1. Record approved parameter values in the research register (decision log with evidence).
2. Introduce the strategy-module abstraction (strategy id/version in the candidate contract) with a test proving trend-continuation output is byte-identical.
3. Implement the strategy as a pure function over existing T5/T6 features, emitting the §C contract; signal-free vocabulary; `selected_level` validated with the shared contract.
4. Meet the acceptance criteria C-1 … C-18 and the strategy's own *-A criteria with synthetic tests.
5. Historical and out-of-sample evaluation (§G; criteria C-H*), then forward shadow (C-F*) only after scheduler approval.

**Nothing in this section authorises implementation, parameter values or service activation.**

