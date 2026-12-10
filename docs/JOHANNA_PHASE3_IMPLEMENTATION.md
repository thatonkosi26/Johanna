# Johanna — Phase 3: Integrated Four-Strategy Engine (roadmap 8–23 December 2026)

**Status: ACCEPTED by the user on 4 December 2026** (DD-34 documentation correction, recorded during R-Phase 4/5). The status line that follows, and every "not accepted" statement in this document, is the historical record from before that decision and is kept unchanged. Accepted limitations: `ERR_NO_BUFFER_SPACE` (Windows) is not permanently resolved; Phase 4 does not compare the analysis's own symbol and timeframe with the requested ones (later hardening); production `COST_TERMS` is empty; strategies 2–4 use provisional parameters. The implementation is not reopened.

*Historical status line:* **Status: IMPLEMENTED — AWAITING INDEPENDENT REVIEW AND USER ACCEPTANCE.** Acceptance is the user's decision; no criterion is marked ACCEPTED.

- **Closure cycle (2026-12-04, decisions K1–K13):** coordinator v2 with `EVALUATION_INCOMPLETE`, Phase 4's independent evaluation-integrity scan, the NT-C market-ambiguity guard, strategy-specific Phase 4 wording, and the Day 9 / Day 10 decision records (§3.4–§3.10, §4.2).
- **Days 9 and 10:** the user decided the open STRAT questions on 2026-12-04 (K3–K9). They are no longer blocked; their documentation criteria are IMPLEMENTED (documented) and their behavioural criteria TESTED.
- **Day 16 AC2** (full regression suite passes): met by gate2 on 2026-12-04 for the pre-closure tree (§6.6). **Gate3**, on the post-closure tree, stopped at two legacy test expectations that conflict with coordinator v2 (§6.8). After the authorised correction, **gate4 met AC2 on both Pythons**: 4,532 passed, 1 skipped, exit 0 each (§6.9).
- **Final integrity correction (2026-12-04, after the independent source review):** the coordinator now inspects defect reason codes before the status, so an evaluated status can no longer hide a defect (§3.6, §4.3). **Gate5 met AC2 on both Pythons** for that tree: 4,661 passed, 1 skipped, exit 0 each (§6.10).
- **Exact reason-vocabulary correction (2026-12-04, after the gate5 read-only review):** each strategy's reason codes are now checked against an exact set of the identifiers the implementation emits, not a prefix. A `qualified` result carrying any reason code is a defect (§3.6, §4.4). **Gate6 met AC2 on both Pythons** for that tree: 4,869 passed, 1 skipped, exit 0 each (§6.11).
- **Gate7: E1 coordinator integrity correction (2026-12-04, after the final independent review):** a BR, RR or LS `not_qualified` / `not_applicable` result with no reason code, which the interface never passes on but a forged suite could, was classed `evaluated` at the coordinator and at Phase 4's scan. It is now a defect; TC's legitimate no-code results are unchanged (§3.6, §4.5). **Gate7 met AC2 on both Pythons for its tree** (superseded for the current tree by Gate8): 4,940 passed, 1 skipped, exit 0 each (§6.12). Status: implemented and regression-passed; independent review of the correction and your acceptance are outstanding.
- **Gate8: full strategy-result integrity (2026-12-04, K1 as clarified by the user):** the coordinator's classification takes an optional contract check, and Phase 4's independent scan always applies it. The check is the shared strategy-result contract plus two cross-checks. A forged or malformed result whose identity, version, invalidation, applicability or candidate contradicts that contract is a defect, so every strategy is refused, even when its reason codes and status are consistent. Phase 4 also refuses a qualified TC suite result whose direction contradicts the T6 opportunity. Genuine end-to-end BR, RR and LS paths now go from the real strategy module to a constructed Phase 4 proposal (§3.6, §4.6, §6.13). **Gate8 met AC2 on both Pythons for its tree** (the tree before Gate9): 5,368 passed, 1 skipped, exit 0 each (§6.13). Status: implemented and regression-passed; independent review and your acceptance are outstanding.
- **Gate9: market-analysis binding (2026-12-04, K1 as further clarified by the user, closing F1 of the Gate8 independent review):** Phase 4's scan now also requires every strategy result's `symbol`, `timeframe`, `as_of_utc` and `market_context_ref.context_id` to equal the analysis's exactly; any mismatch in any result refuses every strategy before construction (§3.6, §4.7). Independently reviewed (read-only). Focused regression passed on both Pythons (3,659 passed, 1 skipped, exit 0 each). **Gate9 met AC2 on both Pythons for the current tree**: 5,691 passed, 1 skipped, exit 0 each (§6.14). Not accepted.

Execution DISABLED; shadow scheduler OFF; production `COST_TERMS` empty, so every Phase 4 proposal is `UNVERIFIED`.

**Source of the criteria:** the roadmap artifact *JOHANNA — Development Roadmap 2026–2027*, live version `1796301123-9062` (state v21), Phase "3", read on 2026-12-03. Its 16 tasks and their 48 acceptance criteria were checked word for word against the earlier local copy (identical). The wording in §2 is verbatim. The artifact defines exactly three criteria per task and no criterion IDs; the IDs `P3-Dnn-ACk` below are added only for reference.

## 1. Starting point and approach

Most of the Phase 3 scope was already in source before the Phase 3 dates:
- the four strategies, the shared context, the shared breach classifier and the coordinator (2026-11-21, `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` §1–§10);
- the Phase 1 interface, records and identity work (§12);
- the causality corrections D-2 to D-4 and H-2;
- Range Reversal v2/v3 (L-P3);
- the Phase 3 Day 1 orchestration (`JOHANNA_PHASE3_DAY1_ORCHESTRATION.md`).

This cycle therefore:

1. took every criterion from the artifact;
2. mapped it to source and to existing tests;
3. added tests where a criterion was not explicitly tested (`tests/test_phase3_acceptance.py`);
4. fixed the two defects found in scope (O-1 failure-text determinism; breakout unusable-breach classification; §4);
5. documented the rules each criterion asks to be documented (§3).

**No strategy rule, parameter, strategy version, risk-policy value, journal identity rule or contract v1 module was changed.** Breakout's output does change in one case: a breach candle that is not `tick_observed` now gives `not_evaluable` instead of a rejection (§4.1, D-BR-1). In the closure cycle the coordinator became version 2 (§3.6). This is a **coordinator baseline change, not a trend-continuation output change**: `tests/fixtures/tc_regression_baseline_2026-11-26.json` is **unchanged** (no digest re-pinned), and the coordination digest is compared through a declared v2 → v1 mapping (§5).

**Status vocabulary:**

| Status | Meaning |
|---|---|
| IMPLEMENTED | Code exists |
| TESTED | Code exists and its focused tests pass |
| BLOCKED | Depends on a pending approval or on a check not yet run |
| ACCEPTED | Only the user can give this; no criterion carries it |

## 2. Acceptance-criteria matrix

Test references: `orch` = `test_orchestration.py`, `strat` = `test_strategies.py`, `ti` = `test_trend_integration.py`, `caus` = `test_strategy_causality.py`, `rec` = `test_strategy_records.py`, `int` = `test_strategy_integration.py`, `rret` = `test_range_reversal_event_time.py`, `si` = `test_strategy_interface.py`, `p3` = `test_phase3_acceptance.py`, `p3c` = `test_phase3_closure.py` (closure cycle, new).

| ID | Task | Criterion (verbatim) | Implementation | Tests | Status | Notes |
|---|---|---|---|---|---|---|
| P3-D01-AC1 | Strategy orchestration | Each strategy is evaluated independently | `analysis/strategies.py` `evaluate_strategies` (own deep copy of T6, read-only context, integrity check per strategy) | orch::test_c1_*; p3::test_d11_ac2_*; strat::test_one_rejection_never_suppresses_another_result | **TESTED** |  |
| P3-D01-AC2 |  | One strategy failing does not stop the others | `strategy_interface.evaluate_strategy` per-strategy failure boundary; coordinator v2 classifies the failure as an evaluation defect (`EVALUATION_INCOMPLETE`) | orch::test_c2_* (each of the four); p3::test_d15_ac2_o1_*; p3c::test_exceptions_and_contract_violations_are_defects, test_all_four_defective | **TESTED** | O-1 fixed (address masking). K1: the others still run and stay visible; no candidate is preferred while one is defective |
| P3-D01-AC3 |  | No majority voting and no fixed strategy priority | `strategy_coordination.coordinate` (opposition gives conflict; a defect gives `EVALUATION_INCOMPLETE`; ranking by published criteria; identity never decides) | orch::test_c1_evaluation_order_gives_no_advantage, test_c3_*; ti::test_trend_continuation_gets_no_priority_in_a_conflict; p3::test_d14_ac2_*, test_d12_d14_two_versus_two_*; p3c::test_a_defect_takes_priority_over_a_conflict | **TESTED** |  |
| P3-D02-AC1 | Trend continuation regression | Output matches the baseline | `analysis/strategy_trend.py` (mapped from T6, not recomputed) | ti::test_outcomes_match_the_pre_integration_baseline, test_decisions_match_every_captured_baseline, test_records_and_journal_match_the_baseline, test_other_strategies_and_coordination_are_unaffected | **TESTED** | Baseline `tc_regression_baseline_2026-11-26.json` unchanged. TC output unchanged; the coordinator v2 digest is compared through the declared v2 → v1 mapping (§5) |
| P3-D02-AC2 |  | Evidence and decision record produced | `strategy_records.decision_record`; journal `analysis_record` | ti::test_journal_record_keeps_tc_provenance; rec::test_trend_continuation_record_on_the_live_pipeline | **TESTED** | Regression report §5 |
| P3-D02-AC3 |  | Version unchanged unless a change was decided | `strategy_trend` version 2 | ti::test_strategy_version_is_recorded_everywhere; p3::test_d15_ac3_* | **TESTED** | TC v2 unchanged |
| P3-D03-AC1 | Breakout and retest detection | Breakout levels come from market structure | `strategy_breakout` BR1 (`level_before`, swing clusters confirmed before the window) | strat::test_breakout_needs_a_level_established_before_the_window, test_level_before_never_uses_later_pivots; caus::test_d2_breakout_*; p3::test_d03_ac1_* | **TESTED** |  |
| P3-D03-AC2 |  | Detection uses closed bars only | tick_observed checks; shared classifier `unusable` | strat::test_breakout_input_failures_are_not_evaluable; caus::test_d4_prefix_invariance; p3::test_d03_ac2_detection_uses_closed_bars_only; p3c::test_k10_* | **TESTED** | **Defect fixed** (D-BR-1, §3.9): an unusable breach was reported as a rejection. K10: proved unreachable through trusted T4 |
| P3-D03-AC3 |  | Unit tests on labelled examples pass | — | p3::test_d03_d05_d07_ac3_labelled_examples (BR rows, incl. mirrored), test_d03_d05_d07_mirror_examples_*; strat::test_breakout_* | **TESTED** |  |
| P3-D04-AC1 | Breakout confirmation and invalidation | Confirmation rules documented | §3.1; `PARAMETER_REGISTER` BR-P1..P8 | — | **IMPLEMENTED** | Documentation criterion |
| P3-D04-AC2 |  | A failed retest invalidates the candidate | BR4 hold → `br_retest_failed` (an invalidation code) | strat::test_breakout_invalidations; si::test_invalidated_setups_name_their_invalidation_reasons; p3 labelled `br_failed_retest_*` | **TESTED** |  |
| P3-D04-AC3 |  | False-breakout cases tested | Shared classifier `rejected_breach` → `br_false_breakout` | strat::test_false_breakout_is_not_a_breakout, test_breakout_and_sweep_never_qualify_on_the_same_event; p3 labelled `br_false_breakout*` | **TESTED** |  |
| P3-D05-AC1 | Range regime and boundaries | Range boundaries computed reproducibly | `strategy_range` v3, `levels_at` event-time boundaries | rret::test_c_the_decision_at_t_is_identical_whatever_follows, test_b_*; p3::test_d05_ac1_range_boundaries_are_reproducible | **TESTED** | v2 oracle preserved (rret::test_h_v2_is_reproduced_exactly) |
| P3-D05-AC2 |  | Regime state is explicit: range / not range / unknown | RR1: ranging / not_applicable / not_evaluable | p3::test_d05_ac2_regime_state_is_explicit_range_not_range_unknown | **TESTED** |  |
| P3-D05-AC3 |  | Tests on trending and ranging samples pass | — | strat::test_range_reversal_valid_setup, test_range_reversal_is_not_applicable_in_a_trend; p3 labelled `rr_*` | **TESTED** |  |
| P3-D06-AC1 | Range reversal confirmation | Entry requires confirmed rejection at a boundary | RR reaction (touch + close back inside) + confirmation close | strat::test_range_reversal_rejections (`rr_confirmation_missing`, `rr_no_reversal_evidence`); p3 labelled `rr_no_confirmed_rejection` | **TESTED** | Wording: no entry is produced by any strategy; Phase 4 constructs |
| P3-D06-AC2 |  | A break of the range invalidates the candidate | `rr_range_broken` (invalidation code) | strat::test_a_broken_range_is_breakout_territory; si::test_a_broken_range_is_an_invalidation; p3::test_d06_ac2_* | **TESTED** |  |
| P3-D06-AC3 |  | Tests pass | — | rret (28), strat RR tests, p3 RR tests | **TESTED** |  |
| P3-D07-AC1 | Liquidity pools and sweeps | Pools identified from prior highs and lows | `strategy_sweep` references: equal-extreme clusters (≥ 2 pivots) or last confirmed swing at the window open | caus::test_d2_sweep_keeps_the_historical_reference_composition, test_d2_the_sweep_last_swing_is_the_one_known_at_the_window_open | **TESTED** |  |
| P3-D07-AC2 |  | Sweep defined with explicit thresholds | LS-P3 0.1–1.5 ATR; shared classifier | strat::test_liquidity_sweep_rejections; p3 labelled `ls_shallow_*`, `ls_excessive_*` | **TESTED** |  |
| P3-D07-AC3 |  | Tests on labelled sweeps pass | — | p3::test_d03_d05_d07_ac3_labelled_examples (LS rows, incl. mirrored); strat::test_liquidity_sweep_* | **TESTED** |  |
| P3-D08-AC1 | Reclaim and reversal | Reclaim confirmation rule documented | §3.3 | — | **IMPLEMENTED** | Documentation criterion |
| P3-D08-AC2 |  | A failed reclaim invalidates the candidate | `ls_reclaim_lost` / `ls_accepted_beyond_level` | strat::test_lost_reclaim_invalidates_the_sweep; p3::test_d08_ac2_* | **TESTED** |  |
| P3-D08-AC3 |  | Tests pass | — | strat LS tests; caus::test_d3_*; p3::test_d08_sweep_reclaim_and_qualified_reversal_are_distinct | **TESTED** |  |
| P3-D09-AC1 | Liquidity-sweep stop reference (NEEDS STRAT) | Chosen reference and alternatives documented | §3.4: `sweep_extreme` chosen; alternatives `swept_level` and `last_confirmed_swing` documented with reasons for rejection | p3c::test_k6_stop_references_per_strategy; strat::test_liquidity_sweep_valid_setup_and_rq_ls_6_reference | **IMPLEMENTED** | Documentation criterion. Decided K3 (2026-12-04) |
| P3-D09-AC2 |  | Decision owner recorded | §3.4: decision owner = the user (project owner), 2026-12-04, with rationale | — | **IMPLEMENTED** | Documentation criterion |
| P3-D09-AC3 |  | Implementation matches the decision | `strategy_sweep` LS1 `structure_reference.kind = sweep_extreme`; Phase 4 0.25 × ATR14 buffer | caus::test_d3_the_structure_reference_is_still_the_furthest_extreme; p3c::test_k6_stop_references_per_strategy, test_strategies_2_to_4_construct_end_to_end_on_both_sides[*liquidity_sweep_reversal*] | **TESTED** | LS1 kept; no LS2 |
| P3-D10-AC1 | Structural stops and targets (NEEDS STRAT) | Stops are based on structure, not fixed distances alone | Phase 4 stop = strategy `structure_reference` ∓ 0.25 × decision-candle ATR14, rounded away from entry, protective-side check (§3.5) | int::test_a_breakout_candidate_is_constructed_by_the_same_phase4; p3::test_d10_ac1_ac3_*; p3c::test_strategies_2_to_4_construct_end_to_end_on_both_sides, test_stop_rounds_away_from_entry_and_target_toward_entry, test_a_stop_not_beyond_the_closing_price_is_refused | **TESTED** | K4/K6 decided 2026-12-04; buffer provisional baseline |
| P3-D10-AC2 |  | Each strategy keeps its own stop and target logic | Per-strategy `structure_reference` kind and `selected_level`; strategy-specific Phase 4 wording (K12) | p3::test_d10_ac2_each_strategy_keeps_its_own_structure_reference; p3c::test_k6_*, test_k12_* | **TESTED** | Scope per K9: structural, causal and executable-price correctness |
| P3-D10-AC3 |  | Reward-to-risk recorded for every candidate | `coordination.estimates`; Phase 4 `gross_reward_risk`; net gate unverified without cost terms | p3::test_d10_ac1_ac3_*, test_d10_a_candidate_without_an_estimable_ratio_says_so; p3c::test_gross_1_to_2_is_enforced_at_phase4, test_k5_k9_net_reward_risk_stays_unverified_with_empty_production_costs | **TESTED** | Gross recorded and enforced (1:2). Net 1:2 is mandatory but **unverified**: `COST_TERMS` empty (K5, K9) |
| P3-D11-AC1 | Shared context integration | Shared context computed once per cycle | `build_context` called once in `evaluate_strategies` | p3::test_d11_ac1_shared_context_is_computed_once_per_cycle; strat::test_every_strategy_shares_one_context; orch::test_c1_every_strategy_is_evaluated_exactly_once_* | **TESTED** |  |
| P3-D11-AC2 |  | Strategy results are not merged or overwritten | Separate results and records; coordinator read-only | rec::test_one_strategys_result_cannot_overwrite_anothers, test_records_are_independent_copies; p3::test_d11_ac2_*; orch::test_c3_the_coordinator_never_alters_or_drops_a_result | **TESTED** |  |
| P3-D11-AC3 |  | Tests confirm independence of results | — | orch::test_c1_a_strategy_altering_its_t6_input_cannot_alter_anothers, test_c2_*; rec::test_all_four_strategies_consume_the_same_context_snapshot | **TESTED** |  |
| P3-D12-AC1 | Overlap and conflict tests | Overlapping candidates are all recorded | `candidates`, `ranking`, `deferred` (with reasons), journal | strat::test_agreeing_duplicates_keep_every_record; p3::test_d12_ac1_overlapping_candidates_are_all_recorded | **TESTED** |  |
| P3-D12-AC2 |  | False breakouts handled per strategy | Shared classifier: BR rejects, LS evaluates | strat::test_breakout_and_sweep_never_qualify_on_the_same_event; p3::test_d12_ac2_* | **TESTED** |  |
| P3-D12-AC3 |  | Conflicts are surfaced, not hidden | `CONFLICT_NO_PREFERENCE`, both directions listed | strat::test_conflicting_directions_get_no_preference; int::test_d1_opposing_candidates_block_every_proposal; p3::test_d12_ac3_*, test_d12_d14_two_versus_two_* | **TESTED** |  |
| P3-D13-AC1 | Range-versus-trend conflicts | Range and trend results are both visible | Both records always present; coordination rows | p3::test_d13_ac1_ac2_both_results_visible_and_neither_suppresses_the_other, test_d13_range_and_trend_cannot_both_qualify_on_one_candle | **TESTED** | Same candle and timeframe: at most one can qualify (TC1 trending, RR1 ranging) |
| P3-D13-AC2 |  | Neither strategy suppresses the other | Coordinator read-only; no priority | p3::test_d13_ac1_ac2_*; ti::test_trend_continuation_gets_no_priority_in_a_conflict, test_identical_candidates_tie_regardless_of_strategy_identity_or_order | **TESTED** |  |
| P3-D13-AC3 |  | Conflict passed to the decision layer | Phase 4 recomputes coordination; `strategy_conflict` refusal; `evaluation_integrity` and `market_ambiguity` refusals | p3::test_d13_ac3_range_versus_trend_conflict_is_passed_to_the_decision_layer; p3c::test_phase4_*, test_nt_c_* | **TESTED** |  |
| P3-D14-AC1 | Candidate comparison | Agreement and disagreement computed per instrument and time | Duplicate key symbol \| timeframe \| direction \| candle \| edges; journal stores coordination with its analysis | p3::test_d14_ac1_agreement_is_computed_per_instrument_and_time | **TESTED** | The coordination block does not repeat symbol/time itself; the suite and the journal record carry them (output unchanged to keep the pinned baseline) |
| P3-D14-AC2 |  | No simple majority voting | Any opposing qualified result → conflict | orch::test_c3_agreement_never_outvotes_disagreement; p3::test_d14_ac2_no_simple_majority_voting | **TESTED** |  |
| P3-D14-AC3 |  | Plain-language explanation generated | `final.reasons` | p3::test_d14_ac3_plain_language_explanation_for_every_outcome (all seven states, incl. `EVALUATION_INCOMPLETE`) | **TESTED** | Reasons are terse English phrases |
| P3-D15-AC1 | Evidence and journal records | Every candidate has evidence attached | Interface requires evidence for qualified; journal keeps it | si::test_evidence_requirements; int::test_journal_records_all_four_strategy_decisions_with_evidence; p3::test_d15_ac1_* | **TESTED** |  |
| P3-D15-AC2 |  | Journal entries can be reproduced from inputs | `analysis_record` pure; fingerprint from content | ti::test_baseline_capture_is_deterministic; p3::test_d15_ac2_journal_entries_are_reproducible_from_inputs, test_d15_ac2_o1_* | **TESTED** | O-1 fixed |
| P3-D15-AC3 |  | Strategy version present in every record | Contract `strategy_version`; journal records | ti::test_strategy_version_is_recorded_everywhere; p3::test_d15_ac3_* | **TESTED** |  |
| P3-D16-AC1 | Phase 3 acceptance | All four strategies run in one engine | Live pipeline `market_analysis._strategies` | p3::test_d16_ac1_all_four_strategies_run_in_one_engine; int::test_analysis_envelope_carries_the_suite_and_coordination | **TESTED** |  |
| P3-D16-AC2 |  | Full regression suite passes | — | Full runs: **§6.14 (gate9, current tree after the Gate9 market-analysis binding, met)**; §6.13 (gate8, tree before Gate9, met); §6.12 (gate7, tree before Gate8, met); §6.11 (gate6, exact-vocabulary tree before the E1 correction, met); §6.10 (gate5, prefix-vocabulary tree, met); §6.9 (gate4, post-closure tree before the integrity corrections, met). Earlier: §6.6 (gate2, pre-closure tree, met); §6.8 (gate3, stopped at its first failure, not complete) | **TESTED** (gate9 met on both Pythons for the current tree, after the Gate9 market-analysis binding correction, §6.14; gate8 met for the tree before Gate9, §6.13) | Residual risk: `ERR_NO_BUFFER_SPACE` not permanently resolved (§6.6). *(Tests reference corrected 2026-12-04: it previously cited gate3 as the final run)* |
| P3-D16-AC3 |  | Independence of strategy results confirmed | — | All D01/D11 tests; Day 1 independent review (11/11 probe) | **TESTED** |  |

## 3. Rules documented by this phase

### 3.1 Breakout confirmation, retest and invalidation (Day 4 AC1)

Code: `analysis/strategy_breakout.py`; parameters in `strategy_params.PARAMETER_REGISTER` BR-P1 to BR-P8, all `PROVISIONAL_UNVALIDATED`.

The checks run in this order:

1. **BR1:** a level confirmed before the search window, with at least the minimum strength.
2. **BR2:** an accepted break by the shared classifier. A close beyond by `br_break_close_atr` × ATR, with no close back inside within the reclaim window. A breach that closes back inside is a *rejected breach*, and that belongs to the sweep strategy.
3. **BR3:** a retest, meaning price returns to within tolerance of the broken level inside the retest window.
4. **BR4:** a hold. The retest must not close back inside the level. If it does, `br_retest_failed` invalidates the candidate.
5. **BR5:** confirmation. A close beyond the retest extreme, recent enough.
6. **BR6:** an opposing level, through the shared contract with 1.0 ATR clearance.

The reason codes are: `br_false_breakout`, `br_retest_failed`, `br_retest_pending`, `br_confirmation_missing`, `br_no_established_level` and `br_no_selected_level`.

### 3.2 Range regime, boundaries and reversal (Days 5–6)

Code: `analysis/strategy_range.py`, version 3; the v2 oracle is kept at `tests/fixtures/strategy_range_v2_reviewed_2026-12-01.py.txt`.

The regime state is explicit:

| T6 regime | Range state | Status |
|---|---|---|
| `ranging` | range | Evaluated |
| `trending` / `transitional` | not range | `not_applicable` (`rr_no_range`) |
| `undetermined` / missing | unknown | `not_evaluable` (`rr_input_unavailable`) |

Boundaries are the support and resistance as known at the reaction candle's close (`levels_at`; v3 uses the ATR at that close). Then the checks are:
- width of at least 3 ATR;
- not broken (`rr_range_broken`, an invalidation);
- a reaction at the boundary (touch plus close back inside);
- confirmation (a close beyond the reaction candle's extreme).

### 3.3 Liquidity pools, sweep, reclaim and reversal (Days 7–8)

Code: `analysis/strategy_sweep.py`; parameters LS-P1 to LS-P6.

- **Pools:** an equal-extreme cluster of at least 2 pivots, or else the last confirmed swing, as they stood when the window opened.
- **Sweep:** a rejected breach (shared classifier) with penetration between `ls_min_penetration_atr` (0.1) and `ls_max_penetration_atr` (1.5) × ATR. These are explicit thresholds: `ls_penetration_insufficient` and `ls_penetration_excessive`.
- **Reclaim:** a close back inside within the reclaim window. The **reclaim confirmation rule** is that the reclaim must not be lost: a later close back beyond the level gives `ls_reclaim_lost` (an invalidation), or `ls_accepted_beyond_level` when the move became an accepted break.
- **Qualified reversal:** additionally a close beyond the sweep candle's opposite extreme (`ls_confirmation_missing` otherwise).

A sweep, a reclaim and a qualified reversal are separate events in the record (`sweep`, `reclaim`, `confirmation`).

### 3.4 Liquidity-sweep stop reference: decision record (Day 9) — DECIDED (K3)

| Field | Content |
|---|---|
| Question | RQ-LS-6: which structure reference feeds Phase 4's existing stop methodology for a sweep candidate? |
| Decision | **`sweep_extreme`**: the furthest excursion of the sweep event. Strategy version **LS1 is kept** (no LS2) |
| Stop construction | Phase 4's unchanged methodology: reference ± 0.25 × decision-candle ATR14 (the provisional baseline, §3.5), rounded to the tick **away from entry**, then the protective-side check |
| Alternative rejected: `swept_level` | The swept reference level lies *inside* the sweep excursion. A stop beyond it plus the buffer can sit within the range price has just traded through, so the event that defines the setup would already have taken it out |
| Alternative rejected: `last_confirmed_swing` | It may lie far from the sweep event and ignore it, so the stop would no longer be tied to the structure that defines the setup, and its distance would vary arbitrarily (`strategy_params.PARAMETER_REGISTER["RQ-LS-6"]`) |
| Decision owner | **The user (project owner)**, decision K3 in the Phase 3 closure brief |
| Decision date | 2026-12-04 |
| Rationale | The sweep extreme is the structural point the reversal hypothesis depends on. If price trades back beyond it, the sweep-and-reclaim reading is invalid. It is also the reference the code and tests already implement, so no strategy version change is needed |
| Evidence status | **No empirical claim.** The choice is structural reasoning only. It has not been validated on market data, and no statement is made about frequency, win rate or profitability |
| Implementation matches the decision | Yes: `strategy_sweep.py` sets `structure_reference.kind = "sweep_extreme"`. Tested by `caus::test_d3_the_structure_reference_is_still_the_furthest_extreme` and `p3c::test_k6_stop_references_per_strategy`, and end-to-end on both sides by `p3c::test_strategies_2_to_4_construct_end_to_end_on_both_sides` |

### 3.5 Structural stops and targets (Day 10) — DECIDED (K4–K9)

**Scope (K9).** Day 10 covers structural, causal and executable-price correctness only. Deferred, and not claimed: costs, net reward-to-risk verification, position sizing evidence, risk approvals, margin and swap. `COST_TERMS` stays empty and no cost is invented, so every Phase 4 proposal is `UNVERIFIED` and none is approved.

**Stop references (K6, confirmed; no version change):**

| Strategy | Structure reference | Version |
|---|---|---|
| Trend continuation | `L_last` (BUY) / `H_last` (SELL), the last confirmed swing | TC v2 |
| Breakout and retest | `retest_extreme` | BR1 |
| Range reversal | `reaction_extreme` | RR v3 |
| Liquidity sweep | `sweep_extreme` (§3.4) | LS1 |

**Construction (Phase 4, `risk_engine._construct`):**

| Element | Rule | Decision |
|---|---|---|
| Entry | Market, at the ask (BUY) or the bid (SELL) | Unchanged |
| Stop | Reference − 0.25 × ATR14 (BUY) / + 0.25 × ATR14 (SELL), with ATR14 from the decision candle | **K4:** 0.25 is a *provisional baseline*, not a validated value |
| Stop rounding | To the tick, **away from entry** (BUY down, SELL up) | K4: kept |
| Protective side | The stop must lie beyond the closing-side price (BUY: below the bid; SELL: above the ask). Otherwise `stop_direction` refuses | K4: kept |
| Target | The near edge of the strategy's `selected_level`, revalidated by the shared target contract, rounded to the tick toward entry | Unchanged |
| Gross reward-to-risk | ≥ 1:2 with the spread included; otherwise `reward_risk` refuses | **K5:** kept |
| Net reward-to-risk | ≥ 1:2 is **mandatory**; with empty `COST_TERMS` it cannot be verified, so the proposal is `UNVERIFIED` | **K5:** the net gate is not weakened |

Reward-to-risk is recorded as an estimate for every qualified candidate (`coordination.estimates`) and as `gross_reward_risk` on every constructed proposal.

**Parameters (K8).** BR-P1..P8, RR-P1..P7 and LS-P1..P6 are accepted as `PROVISIONAL_UNVALIDATED`. Nothing was tuned.

### 3.6 Coordination (Days 11–14) — coordinator version 2 (K1, D-ORCH-1, Policy A)

Unchanged from version 1:
- The four records are read, never altered.
- Every candidate is either preferred or deferred with a reason.
- Duplicates are recognised by the key symbol | timeframe | direction | candle | level edges. That makes agreement scoped per instrument and time. The journal stores each coordination with its analysis's symbol, timeframe, `as_of_utc`, `snapshot_id` and `context_id`.
- **Opposing directions** give `CONFLICT_NO_PREFERENCE`. Any opposing qualified result blocks a preference, so 3-versus-1 and 2-versus-2 are both conflicts. No ranking is computed across a disagreement, and Phase 4 refuses every strategy with `strategy_conflict`.
- **Same-direction candidates** are ranked by the published criteria (meets the minimum, then estimated ratio, then fewer cautions). An exact tie gives `CANDIDATES_TIED`. Strategy identity is never a tie-breaker, and there is no voting.
- Every final state has plain-language reasons (`final.reasons`).
- **Range versus trend:** TC1 requires `trending` and RR1 requires `ranging`, so on one candle and timeframe at most one of them can qualify. The other stays visible with its own status. A constructed opposing pair reaches Phase 4 as a conflict (`p3::test_d13_ac3_…`).

**New in version 2:**
- **Evaluation integrity.** Every result is classified as `evaluated`, `input_unavailable` or `defect` (`strategy_coordination.classify_result`). The classification is recorded in a new `evaluation_integrity` block.
- **Defects** block every preference:
  - `contract_violation`;
  - `<prefix>evaluation_error` (an exception inside the strategy);
  - an unknown or unrecognised reason code, including another strategy's code;
  - a missing explanation (no reason codes): on `not_evaluable` for every strategy (TC: unless its evidence fallback applies), and, since Gate7 (finding E1), on `not_qualified` and `not_applicable` for BR, RR and LS, whose contract requires a reason code;
  - a malformed record (not a mapping, codes not a list of non-empty strings, an unknown status, `qualified` without a bullish or bearish direction);
  - a missing strategy result.
- **Recognised input unavailability is not blocking.** The explicit allowlist:

  | Strategy | Allowlisted `not_evaluable` codes |
  |---|---|
  | Trend continuation | `tc_input_unavailable`, `tc_htf_unavailable`, and the T6 failed-check and veto ids TC carries on R5: `TC1_regime`, `TC2_bias`, `TC3_long_term`, `TC4_pullback`, `TC5_resumption`, `TC6_clearance`, `V1_ema50_structure_break`, `V2_swing_context_conflict` (K2) |
  | Breakout and retest | `br_input_unavailable`, `br_htf_unavailable` |
  | Range reversal | `rr_input_unavailable`, `rr_htf_unavailable` |
  | Liquidity sweep | `ls_input_unavailable`, `ls_htf_unavailable` |

  K2: `tc_input_unavailable` is **not** added to TC's R5 output, and there is no TC version bump. TC's output is unchanged.
- **Interpretation recorded for review (K1 × K2).** T6 can mark a TC check `unavailable` and still leave TC's code list empty. A TC `not_evaluable` result with **no** codes is classed as input unavailability **only** if its evidence contains a TC1–TC6 check with result `unavailable`; that evidence is the explanation. Without such evidence the empty list is a missing explanation, which is a defect. This fallback applies to TC only (`p3c::test_tc_without_codes_is_input_unavailable_only_with_unavailable_check_evidence`).
- **New final state `EVALUATION_INCOMPLETE`.** It takes priority over every preference state, including conflict, and over `NO_CANDIDATE`. Qualified results stay visible as candidates but are deferred ("evaluation incomplete: another strategy was not reliably evaluated"). `NOT_EVALUABLE` (no shared context) is still decided first, and any defects are added to its reasons.
- **Behaviour change (decided).** A strategy that raises or breaks the contract used to give `NO_CANDIDATE` and now gives `EVALUATION_INCOMPLETE`. A sole surviving qualified strategy is no longer preferred while another was not reliably evaluated, because the unevaluated strategy could have produced an opposing candidate. Three existing orchestration tests changed (§4.2): two had their expected state changed from `NO_CANDIDATE` to `EVALUATION_INCOMPLETE` (`test_c2_a_failing_strategy_never_becomes_the_candidate`, `test_c2_all_four_failing_still_gives_four_explicit_results`), and one kept its expectations and gained two assertions (`test_c2_one_strategy_raising_does_not_stop_the_others`: `EVALUATION_INCOMPLETE`, no preference). *(Corrected 2026-12-04 after the independent source review; this sentence previously said "two".)*
- **Defect codes are inspected before the status (final integrity correction, 2026-12-04, §6.10).** The independent source review found that `classify_result` classified `qualified`, `not_qualified` and `not_applicable` as evaluated *before* inspecting the reason codes, so such a result carrying `contract_violation`, `<prefix>evaluation_error` or an unknown code was classed `evaluated`. Phase 4's own scan uses the same function and inherited the bypass. The live pipeline could not produce these shapes (the interface turns any contract breach into `not_evaluable` / `contract_violation`), but a forged or hand-built suite could. Corrected: for a result of **any** status, `contract_violation`, any `…evaluation_error` code, and any code outside the strategy's own reason vocabulary (`REASON_VOCABULARY`, identical to the registered `REASON_PREFIXES` the interface enforces: TC `tc_`/`TC`/`V`, BR `br_`, RR `rr_`, LS `ls_`) are defects, checked before the status. The allowlist, the TC evidence fallback, the coordinator version (2) and the classification version (1) are unchanged. *(The prefix vocabulary was superseded by the exact vocabulary in the next bullet; gate5 tested this prefix version.)*
- **Exact reason vocabulary (exact-vocabulary correction, 2026-12-04, §4.4, §6.11).**
  - *Why the prefixes were not enough.* The gate5 read-only review showed that any identifier starting with a strategy's prefix passed on an evaluated status, including invented ones (`br_unknown_reason`, `tc_unknown_reason`, `V_UNKNOWN_REASON`, `Vanilla`, `TCxyz`). A `qualified` result carrying codes was also accepted. That does not satisfy K1 ("unknown or unclassified reason identifiers are defects"). Phase 4's scan had the same gap, because it calls the same function.
  - *The rule now.* `REASON_VOCABULARY` is an **exact** set per strategy: every identifier the existing implementation can emit, and nothing inferred from a prefix. Any other code is a defect on a result of any status, whether it starts with the strategy's prefix or belongs to another strategy.
  - *Sources of the vocabulary* (table and code inventory in §4.4):
    - the strategy module's own literal codes;
    - the shared interface's runtime codes `<first prefix>evaluation_error` and `<first prefix>htf_unavailable`;
    - for TC only, T6's six check ids and two veto ids, which TC carries unchanged.
  - *Prohibited codes.* `contract_violation` is never in a vocabulary: it is always a defect. `<prefix>evaluation_error` is registered, because the interface does emit it, but it is still always a defect, checked first.
  - *Qualified results.* A `qualified` result carrying **any** reason code is a defect. This matches the shared contract (`strategy_interface.validate_result`: "a qualified result carries reason codes").
  - *Unchanged.* The allowlist, the TC evidence fallback, coordinator version 2 and classification version 1. No coordination using this classification has ever been journaled, because the closure code has not been deployed, so no compatibility requirement forces a version change.
  - *How alignment is kept.* The coordinator still imports only the risk engine (`test_risk_engine`), so the vocabulary is an explicit table. Tests keep it equal to the implementation, both statically and at runtime (§6.11).
- **Required explanations on non-qualified results (Gate7, finding E1, 2026-12-04, §4.5, §6.12).**
  - *The finding.* The final independent review (E1) found that `classify_result` classed a BR, RR or LS `not_qualified` or `not_applicable` result with **no** reason code as `evaluated`. The interface never passes that shape on (it becomes `not_evaluable` / `contract_violation`), but a forged or hand-built suite reaches the coordinator and Phase 4's scan without the interface. Demonstrated on the gate6 tree: beside a qualified candidate the coordinator still gave `CANDIDATE_FOR_PHASE4_REVIEW`, and Phase 4 constructed a proposal in all 16 forged cases (4 authorised strategies × 2 statuses × recomputed or forged-supplied coordination).
  - *The verified contract.* Each strategy module declares `REASON_CODES_REQUIRED`; the interface (`strategy_interface.validate_result`) requires at least one reason code on every non-qualified result when it is set: BR, RR, LS `True`; TC `False`. TC is legitimately without codes when T6 leaves a not-qualified opportunity without failed conditions (`strategy_trend.py`, documented limitation). TC emits only `qualified`, `not_qualified` and `not_evaluable`; of BR/RR/LS only RR emits `not_applicable`, always with `rr_no_range`. A qualified result never carries a code. No other field (applicability reason, evidence, invalidation, summary) replaces a required reason code; the TC-only evidence fallback for `not_evaluable` is unchanged.
  - *Affected combinations.* BR, RR and LS × `not_qualified` and `not_applicable` with an empty code list (6 combinations). `not_evaluable` with no codes was already a defect for all four.
  - *The rule now.* After the earlier defect checks and before the evaluated statuses, a `not_qualified` or `not_applicable` result without any reason code is a defect when its strategy's contract requires one ("a … result without any explanation: … requires at least one reason code"). The requirement is the explicit table `REASON_CODES_REQUIRED` (the coordinator may import only the risk engine), test-enforced equal to the interface registry and to each module's constant.
  - *Unchanged.* Every earlier rule and its order, the exact vocabularies, the allowlist and TC evidence fallback, TC's legitimate no-code results, coordinator version 2 and classification version 1. No result the interface can produce changes class (every affected shape is one the interface already turns into `contract_violation`, itself a defect), and no coordination using this classification has been journaled, so no compatibility requirement forces a version change. `risk_engine.py` is unchanged: Phase 4 inherits the rule through its own scan.
- **Full strategy-result integrity (Gate8, K1 as clarified by the user, 2026-12-04, §4.6, §6.13).**
  - *The clarification.* After the Gate7 review the user chose the broader reading of K1. Phase 4 must independently reject forged or malformed strategy results whose identity, version, invalidation, applicability or candidate information contradicts the strategy-result contract. It must not rely solely on `setup_status` and `reason_codes`.
  - *The contract.* The authority is the shared interface: `strategy_interface.validate_result` and `validate_candidate`. Both are pure. `result_integrity_errors(strategy_id, result)` (new, pure, never raises) is `validate_result` plus two contradictions that a single result cannot reveal on its own:
    - a `strategy_id` that differs from the suite key it is filed under;
    - a `qualified` result whose `applicability.applicable` is not `True`. Every genuine qualified result is applicable: BR, RR and LS set it, and TC's applicability is `regime == "trending"`, which TC1 requires.
  - *The five categories, as checked:*

    | Category | What is checked |
    |---|---|
    | Identity | Registry identity, `strategy_name`, and the suite key |
    | Version | `strategy_version` (an integer equal to the registry's), `strategy_ref`, `parameter_set` and `parameter_status`, `contract_version`, `market_context_ref.context_version` |
    | Invalidation | The state allowed for the status: qualified `not_invalidated`; `not_qualified` `invalidated` (with reasons) or `not_formed`; `not_applicable` `not_applicable`; `not_evaluable` `not_assessed` |
    | Applicability | Qualified needs `True`; `not_applicable` needs `False` and a reason |
    | Candidate | A qualified result needs a valid candidate whose content id and every field agree with the result; a non-qualified result carries none |

    The same check also covers the other contract fields: timestamps, data quality, dependencies, evidence, and reason-code prefixes.
  - *Where it runs.* `classify_result`, `evaluation_integrity` and `coordinate` take an optional `contract_check`. A result that is not already a defect but breaks the contract is a defect, reported as "the result breaks the strategy-result contract: …". A check that raises also fails closed. The coordinator cannot import the interface, because it may import only the risk engine, so the check is passed in. Without the check, the classification is the unchanged reason-code classification. `market_analysis.py` belongs to the frozen contract v1 and still calls `coordinate(suite)` unchanged; its suites come from the interface, which has already validated each result.
  - *Phase 4 boundary.* `risk_engine._coordination_blocks` always passes `result_integrity_errors` to its own scan, over every result as found in the supplied suite. A defect refuses every strategy with `evaluation_integrity`, before the supplied coordination is compared and before any construction. Phase 4 builds trend continuation from the T6 opportunity and the coordination from the suite's TC result, so a **qualified** TC suite result whose direction differs from the opportunity's is also refused with `evaluation_integrity`.
  - *Unchanged.* Every Gate7 rule and its order, the exact vocabularies, the allowlist and all eight T6 ids, the TC evidence fallback, TC's no-code `qualified` and `not_qualified` results, TC unavailability not blocking BR/RR/LS, coordinator version 2 and classification version 1. No genuine result changes class: every genuine pipeline record passes the check with no errors, so no compatibility requirement forces a version change.
- **Market-analysis binding (Gate9, K1 as further clarified by the user, 2026-12-04, §4.7, §6.14).**
  - *The clarification.* "A strategy result must be internally consistent with its strategy contract and must belong to the exact market-analysis context in which it is evaluated. A mismatch in symbol, timeframe, relevant timestamp or context identity is an integrity defect. Phase 4 must reject it before proposal construction."
  - *The finding it closes (Gate8 independent review, F1).* A qualified record consistently re-labelled with another symbol (`GBPUSD`), timeframe (`M15`) or a foreign `context_id`, with its candidate rebuilt, passed the contract, and Phase 4 approved a proposal from it.
  - *Authoritative values* (traced in the code):

    | Record field | Must equal | Why that value is authoritative |
    |---|---|---|
    | `symbol` | The T6 result's `symbol` | `build_context` takes it from the T6 result, and the interface requires each record to equal the context's (`_foreign_context`) |
    | `timeframe` | The T6 result's `timeframe` | Same as `symbol` |
    | `as_of_utc` | The T6 result's `as_of_utc` | Phase 4 already binds the suite to it (with the snapshot id) |
    | `market_context_ref.context_id` | The suite's `context_id` | The one reference `evaluate_strategies` gives all four records |

  - *Timestamp semantics.* Exact equality of the canonical serialisation (`YYYY-MM-DDTHH:MM:SSZ`), as in every existing comparison: the interface's `timestamps` and `_foreign_context` checks, and Phase 4's suite and same-candle checks. No tolerance, no normalisation.
  - *Failing closed.* A missing or malformed record field mismatches. An authoritative value that is not a non-empty string (or, for `as_of_utc`, not a UTC instant under the existing `features.parse_utc`) cannot be verified, which is also a defect.
  - *Where it runs.* `strategy_interface.analysis_binding_errors(result, analysis)` is a new pure function that never raises. Phase 4's scan (`risk_engine._coordination_blocks`) applies it with the contract check to every result in the supplied suite. It runs at the same point as Gate8's contract check: after the suite is bound to the analysis and before the supplied coordination, construction, sizing and costs. A defect refuses every strategy with `evaluation_integrity`, naming the strategy and the field.
  - *Unchanged.* The coordinator (v2, classification v1; the check is passed in, as at Gate8), `market_analysis.py` and contract v1, and every Gate8 rule.
- **History is preserved.** `coordination_version` is 2 on new coordinations. The journal stores each coordination's own version, so version 1 records keep 1 and nothing is rewritten.

**Phase 4 safeguard (K1).** `risk_engine._coordination_blocks` does not trust any supplied state:
1. it recomputes the coordination from the suite;
2. it runs its **own** integrity scan over every individual result;
3. if any defect exists, it refuses every strategy with check `evaluation_integrity`, and the reason names each defective strategy;
4. it refuses `EVALUATION_INCOMPLETE` explicitly, as defence in depth.

The scan runs before the supplied-coordination comparison. Forged metadata that still claims a candidate is therefore refused, and so is a coordinator that ignored the defect (simulated in `p3c::test_phase4_scans_results_even_if_the_coordinator_itself_ignored_the_defect`). Since Gate8 the scan also applies the full strategy-result contract (`result_integrity_errors`) to every result, and it cross-checks a qualified TC suite result against the T6 opportunity (previous bullet list). Since Gate9 it also binds every result to the analysis (`analysis_binding_errors`: symbol, timeframe, `as_of_utc`, context id).

### 3.7 NT-C: Phase 4 market-ambiguity guard (K11)

Before construction, for **every** strategy, Phase 4 reads the trusted `market_condition.dimensions.directional_bias.state` (`risk_engine._market_ambiguity_blocks`). It reads the state, not the T6 rule id.

| Bias state | Result |
|---|---|
| `undetermined` (T6 R3) | Refused, check `market_ambiguity` |
| `conflicting` (T6 R4) | Refused, check `market_ambiguity` |
| `bullish`, `bearish`, `neutral` | Passes |
| Missing, malformed, unknown, or market condition not trusted | Refused (fail closed) |

- TC-only refusals do **not** block strategies 2–4: T6 R5 (TC's required input unavailable) and the R4 V2 veto (TC's swing context) leave the bias unambiguous (`p3c::test_nt_c_r5_*`, `test_nt_c_the_tc_only_v2_veto_*`).
- The strategy results are not altered, so diagnostics are preserved. The guard's input is recorded in the result as `market_ambiguity`.
- The guard runs after the coordinator authorisation, so the earlier refusals keep their check ids and order.

### 3.8 Clearance limitation (K7): kept and documented

- Breakout and liquidity sweep check 1.0 ATR clearance to the opposing level **at strategy time, against the last close** (BR6 / LS opposing level).
- Range reversal has no clearance check.
- Phase 4 does **not** re-check clearance against the executable price. It revalidates the target's side and structure and enforces gross 1:2.

No new check was added and there is no RR4 (K7).

### 3.9 D-BR-1: breakout unusable breach (K10)

- **Rule:** a breach on a candle that is not `tick_observed` cannot be judged. Breakout returns `not_evaluable` / `br_input_unavailable`, never a rejection. BR1 is kept (no version change).
- **Unreachable through trusted T4.** Any candle that is not `tick_observed` makes the T4 window provisional (T6 R2) or refused (R1). Either way there is no shared strategy context, so Breakout is not evaluable on input grounds before any breach is classified (`p3c::test_k10_an_unusable_breakout_breach_is_unreachable_through_trusted_t4`: newest candle clock-only → R2; closure unknown inside the window → R2; clock-only before later candles → R1).
- **Limitation:** only a hand-built context (tests) can carry such a candle. The correction is exercised there (`p3c::test_k10_a_hand_built_context_still_reaches_the_d_br_1_correction`).
- **Not inspected:** no journal or replay record was inspected for this case.

### 3.10 Phase 4 proposal wording (K12)

Presentation only; the construction arithmetic is unchanged.

| Strategy | Stop basis | Target basis |
|---|---|---|
| Trend continuation | `L_last swing` / `H_last swing` (unchanged text) | `TC6 level` (unchanged text) |
| Breakout and retest | `retest extreme` | `opposing level` |
| Range reversal | `reaction extreme` | `opposite range boundary` |
| Liquidity sweep | `sweep extreme` | `opposing level` |

Before this correction, strategies 2–4 were described with TC's wording ("… swing", "TC6 level") in `stop_loss_basis`, `take_profit_basis` and the `levels`, `target_structure` and `stop_direction` check texts (`p3c::test_k12_*`).

## 4. Changes

### 4.1 Implementation cycle (2026-12-03)

| File | Change | Why |
|---|---|---|
| `src/johanna/analysis/strategy_interface.py` | In the per-strategy failure boundary, memory addresses (`0x` + at least 4 hex digits) in the exception text are masked as `0x...`. Exception type and message are otherwise unchanged | O-1 (Day 1 review): the same failure on the same inputs produced run-dependent summaries and record ids. That breaks Day 15 AC2 ("Journal entries can be reproduced from inputs"). Error paths only; no successful result changes |
| `src/johanna/analysis/strategy_breakout.py` | A breach the shared classifier labels `unusable` (a breach candle not `tick_observed`) now sets the side's `unusable` flag. The existing final step then gives `not_evaluable` / `br_input_unavailable` when nothing qualifies | **Defect found by the new Day 3 AC2 test:** the breach was ignored and the market was *rejected* (`br_break_not_confirmed`). That contradicts the documented rule ("a needed candle not tick_observed … is never a rejection"), and the sweep strategy already follows that rule (`strategy_sweep.py`, `unusable`). The live pipeline cannot reach this case: an accepted T4 window requires every candle to be `tick_observed`. Breakout version stays 1; your decision whether it warrants a version change |
| `tests/test_phase3_acceptance.py` (new) | Phase 3 acceptance suite (§2) | Criteria not explicitly tested before |
| `docs/JOHANNA_PHASE3_IMPLEMENTATION.md` (new) | This document | Phase 3 record and matrix |

`strategy_interface.py` is matched by the replay implementation fingerprint glob (`analysis/*.py`), so the replay implementation fingerprint changes. No replay or registration exists, so nothing recorded is affected.

### 4.2 Closure cycle (2026-12-04, K1–K13)

| File | Change | Decision |
|---|---|---|
| `src/johanna/strategy_coordination.py` | Coordinator v2: `classify_result`, `evaluation_integrity`, the explicit allowlist, the `EVALUATION_INCOMPLETE` state; rows tolerate malformed records instead of raising | K1, K2 |
| `src/johanna/risk_engine.py` | Independent integrity scan and refusal (`evaluation_integrity`); `EVALUATION_INCOMPLETE` refusal reason; NT-C `_market_ambiguity_blocks` for every strategy; strategy-specific wording (`_labels`) | K1, K11, K12 |
| `tests/test_phase3_closure.py` (new) | 133 tests covering K1–K12 (§2 `p3c`) | — |
| `tests/test_orchestration.py` | `test_c2_a_failing_strategy_never_becomes_the_candidate` and `test_c2_all_four_failing_still_gives_four_explicit_results` now expect `EVALUATION_INCOMPLETE` (was `NO_CANDIDATE`) and also check the defect list. `test_c2_one_strategy_raising_does_not_stop_the_others` additionally asserts `EVALUATION_INCOMPLETE` and no preference | K1 (decided behaviour change; each assertion is stricter) |
| `tests/test_strategies.py` | `test_incomplete_evidence_is_never_a_candidate` now uses a recognised code (`br_input_unavailable`) and keeps `NO_CANDIDATE`. The generic fixture code is covered by the new `test_an_unrecognised_not_evaluable_reason_is_an_evaluation_defect` (`EVALUATION_INCOMPLETE`) | K1, K2 |
| `tests/test_strategy_integration.py` | H-1 case "TC qualified with direction `sideways`": v1 crashed in the coordinator (reported as "suite is malformed"); v2 classifies it as a defect, so it is refused by `evaluation_integrity` ("evaluation incomplete"). Still refused, nothing constructed | K1 |
| `tests/test_trend_integration.py` | The coordination digest is compared through `coordination_as_v1` (exactly `coordination_version` 2 → 1 and the `evaluation_integrity` block removed, each checked first). Final state and preferred are compared as captured | K1 (coordinator baseline update; the fixture is unchanged) |
| `tests/test_phase3_acceptance.py` | D14-AC3 adds the seventh state, `EVALUATION_INCOMPLETE` (additive) | K1 |
| `tests/test_htf_context.py`, `tests/test_range_reversal_versions.py` | Two legacy expectations changed to `EVALUATION_INCOMPLETE`, with intent-preserving assertions added (§6.9) | K1/K2; your separate authorisation after gate3 |

**Unchanged:**
- every strategy module and version (TC v2, BR1, RR v3, LS1);
- the risk-policy values (0.25 ATR buffer, gross 1:2);
- `COST_TERMS` (empty);
- the 19 contract v1 modules (manifest verified before and after);
- the TC regression baseline fixture;
- the keep-alive harness (hashes in §6.6);
- the frontend.

The dashboard shows an unknown coordinator state by its raw name, so `EVALUATION_INCOMPLETE` appears as written, with no dedicated label.

Neither changed source file is matched by the replay fingerprint glob (`analysis/*.py`).

### 4.3 Final integrity correction (2026-12-04, after the independent source review)

| File | Change | Why |
|---|---|---|
| `src/johanna/strategy_coordination.py` | In `classify_result`, the `contract_violation`, `…evaluation_error` and reason-vocabulary checks now run **before** the status check, for every status. New constant `REASON_VOCABULARY` (mirrors the registered `REASON_PREFIXES`, so the module still imports only the risk engine, as `test_risk_engine` requires). Docstring updated. *(Prefix version, superseded by the exact vocabulary in §4.4)* | The status-first order let an evaluated status hide a defect code (§3.6) |
| `tests/test_phase3_closure.py` | 129 new tests (§6.10) | Prove the bypass is closed in the coordinator and at Phase 4 |
| `tests/test_strategies.py` | Fixture `not_q`: its generic code `x_code` became `<prefix>x_code`, inside the strategy's own vocabulary | `x_code` lies outside every strategy's vocabulary and is now (correctly) a defect. Without this change, every hand-built suite using the fixture would become `EVALUATION_INCOMPLETE`. No assertion changed |
| `tests/test_strategy_integration.py` | Helper `record`: its non-qualified code `test_not_qualified` became `<prefix>test_not_qualified` | Same reason. No assertion changed |

`src/johanna/risk_engine.py` is **unchanged**: Phase 4's independent scan calls `evaluation_integrity` → `classify_result`, so it applies the corrected order without any Phase 4 change. No strategy module, strategy version, allowlist, risk-policy value, `COST_TERMS`, NT-C, contract v1 module, frontend, keep-alive or timeout file changed.

**Line endings (D5).** The closure cycle's edit scripts unintentionally converted `src/johanna/risk_engine.py` and `tests/test_strategy_integration.py` from CRLF to LF (a whole-file byte change; the content diff is otherwise as in §4.2). This was disclosed by the independent source review. Decision: **not restored**.
- The project has no line-ending convention: no `.gitattributes` and no `.editorconfig`, and Ruff uses its default (`auto`, which keeps each file's own endings). The tree is mixed and mostly LF: `src/johanna` 19 CRLF / 27 LF; `src/johanna/analysis` 11 / 17; `tests` 55 / 95; `docs` 47 of 67 LF.
- Restoring CRLF would change every byte-line of two gate-tested files for cosmetic reasons only.
- Current status: `risk_engine.py` LF (unchanged since gate4, SHA-256 `e3f76fbb…04df`); `test_strategy_integration.py` LF; `strategy_coordination.py` CRLF (kept CRLF by this correction); the other changed test files LF.

**Evidence limitations (unchanged):** the pre-closure content diffs of `strategy_coordination.py` and `test_strategies.py` could not be verified against an exact pre-closure snapshot (Ruff reformatted them after editing). They are not reconstructed here, and the whole earlier change history is not claimed to have been independently reproduced. The baseline is the tested tree; for this correction, exact before/after copies were kept.

### 4.4 Exact reason-vocabulary correction (2026-12-04, after the gate5 read-only review)

| File | Change | Why |
|---|---|---|
| `src/johanna/strategy_coordination.py` | `REASON_VOCABULARY` is now an exact `frozenset` per strategy (table below), not a prefix tuple. `classify_result` treats any code not in that set as a defect (after the `contract_violation` and `…evaluation_error` checks, before the status), and adds "a qualified result carrying reason codes" as a defect. Docstring updated. The file stays CRLF | Prefixes accepted invented in-prefix codes; qualified results could carry codes (§3.6) |
| `tests/test_phase3_closure.py` | The gate5 section was replaced: 337 tests in it, up from 129 (§6.11). The prefix-equality test was removed and replaced by exact-vocabulary consistency tests. The invented filler codes in the gate5 tests (`<prefix>some_rejection`, `V1_ema50_x`) were replaced by real codes | Prove the exact rule in the coordinator and at Phase 4, and keep the table aligned with the implementation |
| `tests/test_strategies.py` | `not_q` now uses a real emitted code per strategy (`FILLER_REASON`): TC `TC4_pullback`, BR `br_no_established_level`, RR `rr_boundary_not_validated` (and `rr_no_range` for `not_applicable`, the only code RR emits with that status), LS `ls_no_sweep`. An unknown strategy id gets no code | The gate5 replacement `<prefix>x_code` was prefix-valid but never emitted. No assertion changed |
| `tests/test_strategy_integration.py` | `record` (used only for TC `not_qualified`) now uses `FILLER_REASON` (TC: `TC4_pullback`, a real T6 failed-check id) | Same reason. No assertion changed |

`src/johanna/risk_engine.py` is **unchanged**: Phase 4's independent scan calls `evaluation_integrity` → `classify_result`. No strategy module, strategy version, allowlist, TC evidence fallback, risk-policy value, `COST_TERMS`, NT-C, K7, contract v1 module, frontend, keep-alive or timeout file changed.

**Exact vocabulary** (sources verified in the code; alignment test-enforced, §6.11):

| Strategy | Module literal codes (source) | Interface runtime codes (`strategy_interface.py`) | T6 codes (`analysis/setups.py`) |
|---|---|---|---|
| TC (`strategy_trend.py`) | `tc_input_unavailable` (:78), `tc_no_selected_level` (:155) | `tc_evaluation_error` (:417), `tc_htf_unavailable` (:460) | checks `TC1_regime`, `TC2_bias`, `TC3_long_term`, `TC4_pullback`, `TC5_resumption`, `TC6_clearance`; vetoes `V1_ema50_structure_break`, `V2_swing_context_conflict`. TC copies T6's `failed_conditions` + `triggered_vetoes` unchanged (`strategy_trend.py`:152) |
| BR (`strategy_breakout.py`) | `br_break_not_confirmed`, `br_confirmation_missing`, `br_conflicting_events`, `br_false_breakout`, `br_input_unavailable`, `br_no_established_level`, `br_no_retest_in_window`, `br_no_selected_level`, `br_retest_failed`, `br_retest_pending` | `br_evaluation_error`, `br_htf_unavailable` | — |
| RR (`strategy_range.py`) | `rr_boundary_not_validated`, `rr_confirmation_missing`, `rr_conflicting_events`, `rr_input_unavailable`, `rr_no_range`, `rr_no_reversal_evidence`, `rr_no_selected_level`, `rr_range_broken`, `rr_range_too_narrow` | `rr_evaluation_error`, `rr_htf_unavailable` | — |
| LS (`strategy_sweep.py`) | `ls_accepted_beyond_level`, `ls_confirmation_missing`, `ls_conflicting_events`, `ls_input_unavailable`, `ls_no_reference_extreme`, `ls_no_selected_level`, `ls_no_sweep`, `ls_penetration_excessive`, `ls_penetration_insufficient`, `ls_reclaim_lost` | `ls_evaluation_error`, `ls_htf_unavailable` | — |

- **Every module code is a literal.** The two codes BR and LS append through a variable (`code = …`) are chosen from literals in the same block. No module builds a prefixed code with an f-string or concatenation; this is asserted on the AST.
- **The runtime codes are built by the interface** from the strategy's first registered prefix. `evaluation_error` comes from its per-strategy failure boundary and `htf_unavailable` from an unavailable higher-timeframe gate. Both are emitted by the real interface for all four strategies in the tests. `htf_unavailable` is allowlisted; `evaluation_error` is always a defect.
- **The T6 identifiers in the brief.** The brief listed `TC2_trend`, `TC3_momentum`, `TC4_structure` and `TC5_volatility`. None of these exists anywhere in `src` or `tests`. T6's actual identifiers (`TC2_bias`, `TC3_long_term`, `TC4_pullback`, `TC5_resumption`) are the ones used here, and they are the same ids already in the unchanged allowlist. Using the brief's names would have invented codes and made every real TC result a defect.
- **Excluded:** `contract_violation` (always a defect). Labels such as `invalid_level_evidence` (`setups.LEVEL_CHECK_CODES`) are evidence values, never reason codes.

### 4.5 Gate7: E1 coordinator integrity correction (2026-12-04, after the final independent review)

| File | Change | Why |
|---|---|---|
| `src/johanna/strategy_coordination.py` | New explicit table `REASON_CODES_REQUIRED` (TC `False`; BR, RR, LS `True`). In `classify_result`, one new defect rule after the qualified checks: a `not_qualified` or `not_applicable` result with no reason code when the strategy's contract requires one. Docstring defect list updated. The file stays CRLF (525 → 552 lines) | Finding E1 (§3.6): a forged no-code BR/RR/LS result passed as evaluated, at the coordinator and at Phase 4 |
| `tests/test_phase3_closure.py` | Import of `REASON_CODES_REQUIRED`; a new final section of 71 tests (module 470 → 541). No existing test changed or removed | Prove the rule, its alignment with the interface, the legitimate no-code results, and Phase 4's independent refusal (§6.12) |

Not changed: `risk_engine.py`, `strategy_interface.py`, every strategy module and version, parameters, the allowlist, the TC evidence fallback, the exact vocabularies, contract v1 modules, risk policy, `COST_TERMS`, NT-C, K7, frontend, keep-alive and timeout files.

### 4.6 Gate8: full strategy-result integrity (2026-12-04, K1 as clarified by the user)

| File | Change | Why |
|---|---|---|
| `src/johanna/analysis/strategy_interface.py` | New pure function `result_integrity_errors(strategy_id, result)`: `validate_result`, plus the suite-key and qualified-applicability rules; never raises. LF, 736 → 768 lines | The shared contract, applied to results taken from a supplied analysis (§3.6) |
| `src/johanna/strategy_coordination.py` | `classify_result`, `evaluation_integrity` and `coordinate` take an optional `contract_check`. The old body is now `_classify` and is unchanged; a contract error or a raising check gives a defect. Docstring paragraph added. CRLF, 552 → 590 lines | The coordinator may import only the risk engine, so the check is passed in |
| `src/johanna/risk_engine.py` | `_coordination_blocks`: the scan passes `result_integrity_errors` (imported at call time), and a qualified TC suite result whose direction contradicts the T6 opportunity is refused with `evaluation_integrity`. `_recompute_coordination` is unchanged. LF, 2190 → 2217 lines | The Phase 4 boundary (§3.6) |
| `tests/test_risk_engine.py` | **Purity test changed (disclosed):** the risk engine's allowed internal imports gain `johanna.analysis.strategy_interface`, with a comment. CRLF, 791 → 794 lines | The test pins that import set exactly. The interface is a pure analysis module (no I/O, no clock); the import is lazy, inside the scan |
| `tests/risk_fixtures.py` | New `retime_record`. `envelope()` re-times each genuine suite record consistently: its time, `timestamps`, and its candidate's time and recomputed content id. CRLF, 307 → 320 lines | `envelope()` moved only the record's `as_of_utc`, leaving records the contract rejects (`timestamps.as_of_utc` mismatch) |
| `tests/test_strategy_integration.py` | `record()` builds contract-consistent records. A qualified record gets applicability `True`, the `not_invalidated` state, one passing evidence item labelled as a fixture, and a candidate from the interface's own builder. A non-qualified record gets the `not_formed` state and no candidate. LF, 471 → 499 lines | The hand-built records were contract-invalid, and the new scan correctly refused them |
| `tests/test_phase3_closure.py` | New helper `_consistent(status)`, applied to the injected record in three control tests: `test_phase4_still_constructs_beside_recognised_input_unavailability`, `test_nt_c_r5_tc_input_unavailability_does_not_block_strategies_2_to_4` and `test_phase4_still_constructs_beside_a_legitimate_tc_result_without_codes`. **Their assertions are unchanged.** LF, 1296 → 1319 lines | These controls changed a record's status without the status-dependent fields (candidate, invalidation, applicability), so the records contradicted the contract |
| `tests/test_phase3_result_integrity.py` | New, 428 tests (§6.13). LF, 681 lines | The Gate8 evidence |

**Fixture changes, stated plainly.** The new rule first failed 469 tests, then 106, then 6 (`p3/gate8/fallout1-3.log`). Every failure was a hand-built fixture producing a record the contract rejects. Each was fixed by making the fixture contract-consistent. No assertion was weakened, no test was removed, and no harness configuration changed. The genuine pipeline records were unaffected: `REAL_BUY`, `REAL_SELL` and the genuine BR/RR/LS records pass the check with no errors.

Not changed: every strategy module, version and parameter; feature contract v1 (19/19 hashes OK); `market_analysis.py`; the allowlist, the TC evidence fallback and the exact vocabularies; coordinator version 2 and classification version 1; the 0.25 ATR buffer and its rounding; gross and net R:R policy; `COST_TERMS`; K7; NT-C; frontend; timeouts; scheduler and execution configuration.

### 4.7 Gate9: market-analysis binding (2026-12-04, K1 as further clarified by the user)

| File | Change | Why |
|---|---|---|
| `src/johanna/analysis/strategy_interface.py` | New `ANALYSIS_BINDING_FIELDS` and pure `analysis_binding_errors(result, analysis)` (never raises); imports `parse_utc` from `features`, already a dependency. LF, 768 → 816 lines | The binding rule (§3.6) |
| `src/johanna/risk_engine.py` | `_coordination_blocks`: the scan's check is now binding plus contract (`analysis_binding_errors` with the T6 result's symbol, timeframe and `as_of_utc` and the suite's `context_id`, then `result_integrity_errors`), imported at call time from the interface already allowed. LF, 2217 → 2234 lines | The Phase 4 boundary |
| `tests/risk_fixtures.py` | New `bind_record` (generalises `retime_record`, which now calls it): binds a genuine record to a re-labelled analysis consistently (time, symbol, timeframe, `timestamps`, context-reference labels, candidate and its content id). `envelope()` binds the records to its `symbol`. CRLF, 320 → 338 lines | `envelope(symbol="GBPUSD"/"USDJPY")` re-labelled the analysis but left the records on `EURUSD`, which the binding correctly refuses |
| `tests/test_m15.py` | `_m15_envelope` binds its records with `bind_record(..., timeframe="M15")`, instead of setting only their `as_of_utc`; import added. **Assertions unchanged.** CRLF, 403 → 405 lines | It re-labelled the analysis M15 and left the records on H1 |
| `tests/test_phase3_analysis_binding.py` | New, 323 tests (§6.14). LF, 392 lines | The Gate9 evidence |

**Fixture changes, stated plainly.** The development check of the focused set after the source change failed 34 tests (`p3/gate9/fallout1.log`). All 34 were fixtures that re-labelled an analysis's symbol (`GBPUSD`, `USDJPY`) or timeframe (`M15`) without re-labelling its records, which the binding correctly refuses. Both fixtures now bind the records consistently. No assertion was weakened, no test was removed, and no harness configuration changed. The six affected modules then passed (389, `fallout2.log`).

Not changed: the coordinator, `market_analysis.py`, contract v1 (19/19), every strategy module, version and parameter, the allowlist and fallback, the purity allowlist (the import is from the interface already listed), the Gate8 test file, risk policy, `COST_TERMS`, K7, NT-C, frontend, timeouts, scheduler and execution.

## 5. Day 2 — trend-continuation regression report

- **Baseline:** `tests/fixtures/tc_regression_baseline_2026-11-26.json` (captured before integration, per Python version).
- **Checks** (`ti`):
  - the regression set covers every TC outcome;
  - outcomes, reason codes, decisions, records and journal match the baseline;
  - capture is deterministic;
  - the strategy version is recorded everywhere;
  - TC gets no priority in a conflict.
- **Version:** TC version 2, unchanged (no decision to change it).
- **Coordinator v2 (closure cycle).** On all 17 regression scenarios, on Python 3.13 and 3.11, the v2 coordination differs from the pinned v1 coordination **only** by `coordination_version` (2 instead of 1) and the added `evaluation_integrity` block. With exactly those undone, every pinned v1 digest matches. Integrity is complete in every scenario, including `t6_not_evaluable_R5` (TC `not_evaluable` with `TC4_pullback`, which is allowlisted) and `stale_window_refused`. The baseline file was **not** re-pinned; this is a coordinator baseline update, and the TC output did not change.

Result in this cycle: `test_trend_integration.py` passed within the focused runs (1,721/1,721 on both Pythons) and in the final full runs.

## 6. Verification

All runs were sequential: one suite at a time, nothing else running. Logs are in the session scratchpad (`p3/final`, `p3/rerun313`, `p3/diag`, `p3/logs`).

### 6.1 Focused tests during implementation

The 30 strategy, coordination, journal, risk, replay, M15 and HTF modules (`p3/logs/focus_files.txt`):

| Python | Result |
|---|---|
| 3.13.3 | 1,721 passed, exit 0 (5 min 16 s) |
| 3.11.8 | 1,721 passed, exit 0 (5 min 43 s) |

The first runs of `test_phase3_acceptance.py` exposed:
- **one product defect**, the breakout unusable breach (fixed, §4);
- **six errors in the new tests themselves**, corrected without weakening any assertion about product behaviour:
  - wrong assumptions about which helper envelope is qualified;
  - the not-qualified direction field, which by design keeps the furthest-progressed direction;
  - an over-strict plain-language heuristic;
  - a contract-violating helper envelope used for the version check;
  - a shell escape that wrote control characters into a regex.

### 6.2 Final verification cycle (14:40–15:44 UTC)

| Check | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Full regression | **FAILED: 2 failed**, 4,340 passed, 1 skipped, exit 1 (27 min 48 s) | **PASSED:** 4,342 passed, 1 skipped, exit 0 (31 min 03 s) |
| Phase 3 acceptance suite | 59 passed, exit 0 | 59 passed, exit 0 |
| Feature-freeze gate | 345/345, PERMITTED, exit 0 | 345/345, PERMITTED, exit 0 |

The remaining checks ran once:

| Check | Result |
|---|---|
| Ruff check / format | clean / 263 files formatted, exit 0 |
| JavaScript syntax (`node --check`, Node 23.9.0) | 28 files, 0 failures |
| Tree integrity (src, tests, scripts) | TREE_STABLE |

The skip is `test_journal_store.py:107`, a POSIX `chmod` test that does not apply on Windows.

**The 3.13.3 failures:** `test_browser_smoke.py::test_starting_twice_adds_no_timers_or_listeners_and_stop_ends_polling` and `::test_resizing_keeps_the_viewing_position_and_zoom`. Both timed out waiting for the sign-in form, because the browser aborted module loads with `net::ERR_NETWORK_CHANGED`.
- **Wi-Fi event log** (WLAN-AutoConfig, read-only): disconnected 14:51:42 UTC, reconnected 14:52:30, wireless security flapping until 14:54:10, disconnected again 14:54:18, failed reconnects until 14:56:19.
- **Failure times:** the failing tests ran at about 14:52:23 and 14:53:31, lower-bound estimates from the junit durations. Both fall inside that window.
- **Assessment:** an environmental cause (OS network change during the run) is **strongly supported** by the error code and the coinciding Wi-Fi events. It is not a code defect, and no code or test was changed for it.
- **Socket counts:** TIME_WAIT peaked at 2,089 during the browser tests, with no socket-exhaustion error in this run. The socket-exhaustion hypothesis for the earlier `ERR_NO_BUFFER_SPACE` failure stays **unconfirmed**.

### 6.3 Diagnostic isolated reruns (never a substitute for a full run)

The five browser tests that failed in any full run (this cycle, the pre-Phase-3 baseline and the original Day 1 run) passed in isolation: 5/5 on 3.13.3 and 5/5 on 3.11.8.

### 6.4 New complete Python 3.13.3 full run

Run 17:22:47–17:49:42 UTC on the same tree as §6.2 (`tree_stable.txt`: TREE_STABLE, SAME_TREE_AS_FINAL_CYCLE):

| Python | Result |
|---|---|
| 3.13.3 | **FAILED: 1 failed**, 4,341 passed, 1 skipped, exit 1 (26 min 52 s) |

**The failure:** `test_browser_redesign.py::test_public_landing_demo_auth_and_logout`. It timed out waiting for the landing page because the browser could not load one module: `net::ERR_NO_BUFFER_SPACE http://127.0.0.1:57636/assets/modules/quotes.js`. This is the same symptom as the original Day 1 failure on 3.11, in a different test.
- **Failure time:** the test started at about 17:28:49 UTC and ran 13.4 s (estimated from the junit durations).
- **Socket counts:** the 30-second TCP sample at 17:28:52 UTC shows TIME_WAIT = **2,559**, the highest value of the run. The samples on either side are 2,317 (17:28:22) and 2,182 (17:29:23).
- **Wi-Fi event log:** the only WLAN events that day are at 17:15:50 UTC, before the run started. There were none during the run, so the Wi-Fi explanation from §6.2 does not apply here.
- **Diagnostic isolated rerun:** the test passed on its own, 1/1 on 3.13.3 and 1/1 on 3.11.8 (`p3/diag/rerun313_isolated_*.log`). That is diagnostic only.
- **Assessment:** local socket or buffer exhaustion is **supported but not confirmed**:
  - for: `ERR_NO_BUFFER_SPACE` coincides with the run's TIME_WAIT peak;
  - against: §6.2 reached 2,089 without the error, and no direct buffer measurement exists.
- **No code defect was found, and no code, test or timeout was changed.**

### 6.4b Second new complete Python 3.13.3 full run (user-authorised; the last without further approval)

Run 17:54:07–18:10:50 UTC on the same tree (`p3/rerun313b/tree_stable.txt`: TREE_STABLE, SAME_TREE_AS_FINAL_CYCLE).
- **Before starting:** no test or headless-browser process was running. A Johanna backend (`python -m johanna`, PID 2440, started 17:17 UTC) was running and was left untouched, as instructed; it was also running during §6.4. TIME_WAIT at start was 8.
- **Nothing else ran:** no other suite or tool was started during the run.

| Python | Result |
|---|---|
| 3.13.3 | **FAILED: 1 failed**, 4,341 passed, 1 skipped, exit 1 (16 min 35 s) |

**The failure:** `test_browser_b72.py::test_layouts_fit_without_horizontal_scroll[1600-1000-False]`. It timed out waiting for the sign-in form because a module load failed with `net::ERR_NO_BUFFER_SPACE http://127.0.0.1:49895/assets/modules/configuration.js`.
- **Failure time:** the test started at about 17:56:21 UTC and ran 10.8 s.
- **Socket counts:** TIME_WAIT was 1,343 (17:56:09) and 1,756 (17:56:39). The run's peak was **3,770** at 17:59:41, later, and no request failed then.
- **Wi-Fi event log:** no WLAN events during the run.
- **Not retried:** the test was not rerun on its own, per instruction.
- **Assessment:**
  - `ERR_NO_BUFFER_SPACE` has now appeared in three full runs (Day 1 3.11; §6.4; §6.4b), each time in a different browser test.
  - This run shows the **TIME_WAIT count is not a sufficient predictor**: it failed at about 1,500 but survived 3,770.
  - The underlying cause (some local Windows socket or buffer resource) remains **unconfirmed**.
- **No code defect was found, and no code, test, timeout, browser setting or connection handling was changed.**

### 6.5 Gate assessment (2026-12-03; superseded by §6.6)

The gate (AC-ENG-8; Day 16 AC2) is a complete, successful full run on both Python 3.11 and Python 3.13:

| Python | Complete full runs | Gate |
|---|---|---|
| 3.11.8 | §6.2: 4,342 passed, exit 0 | **Met** |
| 3.13.3 | §6.2: 2 failed; §6.4: 1 failed; §6.4b: 1 failed | **NOT MET** |

**Overall: the regression gate is NOT MET.**
- Every 3.13 failure is in a headless-browser test, and each run failed a different test.
- The causes are environmental: strongly supported in §6.2 (a Wi-Fi change), supported but unconfirmed in §6.4 (socket buffers).
- Isolated reruns pass, but they do not replace a full run.
- Timeouts were deliberately left unchanged.
- Day 16 AC2 is therefore BLOCKED, and the Day 1 recommendation in `JOHANNA_PHASE3_DAY1_INDEPENDENT_REVIEW.md` §7 stays conditional.

No further run or harness change will be made without the user's approval. If approved, the options are:
- another complete 3.13 run;
- a harness change that reduces socket churn (a separate decision; it is not a timeout change);
- a diagnosis of the Windows socket-buffer condition.

### 6.6 Gate2: Day 16 AC2 MET (2026-12-04)

After the authorised, test-only keep-alive correction (`tests/test_keepalive_server.py`, a rate-limited reader), the full regression gate ran on an unchanged tree. 3.11.8 was run only after 3.13.3 was clean.

| Python | Window (UTC) | Command | Result |
|---|---|---|---|
| 3.13.3 | 06:49:36–07:04:34 | `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -x -rfEs tests --junitxml=<gate2>/.venv/junit.xml --durations=25` | **4,397 passed, 1 skipped, exit 0** (14 min 55 s) |
| 3.11.8 | 07:04:59–07:21:46 | the same with `.venv311` | **4,397 passed, 1 skipped, exit 0** (16 min 45 s) |

- **Pre-checks on both interpreters:**
  - 4,398 tests collected;
  - tree unchanged since the gate start;
  - no `JohannaNetDiag` session and no netsh trace;
  - backend PID 2440 and MT5 PID 17908 alive.
- **Keep-alive harness hashes (reviewed):**
  - `tests/test_browser_smoke.py` `8d4d96b1e481f921170ec4170688f8c7efd63afaea1b5adeafef59489602d210`;
  - `tests/test_server_backlog.py` `fdc9084b56eda9c62069d9a27d4ef6fe7aa97e601314b7637795d1553b88640e`;
  - `tests/test_keepalive_server.py` `763cd48e49933df4b7a9198f73632ec9eed0e164337b71fbebfaa5dada265011`.
- **During and after the runs:**
  - zero `ERR_NO_BUFFER_SPACE` lines;
  - tree unchanged after each run;
  - PIDs 2440 and 17908 still alive;
  - sampled TIME_WAIT peaked at 749 (3.13.3) and 718 (3.11.8), against 2,089–3,770 in the failing runs of §6.2–§6.4b.
- **The skip** is the POSIX `chmod` test (`test_journal_store.py:107`).
- **Assessment:** Day 16 AC2 is **met** for the tree gate2 ran on.
- **Residual risk:** `ERR_NO_BUFFER_SPACE` is not permanently resolved. The keep-alive harness reduced connection churn, and two clean complete runs are evidence, not proof. The underlying Windows resource condition was never confirmed.

### 6.7 Closure cycle: focused verification (2026-12-04)

The 33 coordinator, Phase 4, journal, replay, strategy, TC-baseline, T6-decision, market-analysis and operations modules, plus the new `test_phase3_closure.py`:

| Python | Result |
|---|---|
| 3.13.3 | 1,593 passed, 1 skipped, exit 0 (94 s) |
| 3.11.8 | 1,593 passed, 1 skipped, exit 0 (101 s) |

Ruff check and format: clean (258 files). The contract v1 manifest (19 modules): all OK after implementation.

The first focused run on 3.13.3 had 23 failures, all expected or test-side:
- **17 TC-baseline coordination digests.** Resolved by the declared v2 → v1 mapping; the fixture is unchanged.
- **2 orchestration tests.** Decided K1 behaviour change.
- **1 strategies test.** Its generic fixture code is now correctly a defect.
- **3 H-1 cases.** Two failed because Phase 4's integrity scan had been placed before the existing "suite is malformed" refusal. The order was restored in the source, so malformed suites keep their original check id. The third (`sideways`) is now correctly classified as a defect.

The first run of the new file had 13 failures, all errors in the new tests:
- wrong field names (`reason` rather than `detail`; `validations` is keyed by area);
- the net R:R shape (a dict with `status` and `value`);
- a SELL near-minimum reference that still met 1:2;
- a clock-only candle in mid-window, which T4 refuses (R1) rather than marking provisional (R2). It is now a third parametrized case.

No product assertion was weakened.

### 6.8 Gate3: final regression after the closure cycle — STOPPED AT THE FIRST FAILURE (NOT MET)

Gate3 used the gate2 driver unchanged except for its own directory and the new collection count.

**Pre-checks on 3.13.3 (08:02:33 UTC), all passed:**
- 4,533 tests collected;
- the three keep-alive hashes as in §6.6;
- tree unchanged since the gate start;
- no `JohannaNetDiag` session and no netsh trace;
- PIDs 2440 and 17908 alive.

| Python | Window (UTC) | Command | Result |
|---|---|---|---|
| 3.13.3 | 08:02:46–08:11:19 | `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -x -rfEs tests --junitxml=<gate3>/.venv/junit.xml --durations=25` | **1 failed, 1,168 passed, exit 1** (8 min 30 s; stopped by `-x`) |
| 3.11.8 | — | — | **Not run** (3.13.3 not clean) |

- **During and after the run:**
  - zero `ERR_NO_BUFFER_SPACE` lines;
  - tree unchanged afterwards and again after the diagnosis;
  - PIDs 2440 and 17908 alive;
  - TIME_WAIT peaked at 772;
  - no TCP/AFD/WFP/resource-exhaustion events.
- **No rerun was made.**

**The failure:** `tests/test_htf_context.py::test_the_coordinator_never_treats_an_htf_unknown_as_a_candidate`. The test expected `NO_CANDIDATE` and got `EVALUATION_INCOMPLETE`.

**Diagnosis** (read-only; no file changed):
- The test coordinates a hand-built suite that holds **only** the Breakout result (`br_htf_unavailable`, which is allowlisted). Coordinator v2 treats the three missing results (TC, RR, LS) as defects, so it gives `EVALUATION_INCOMPLETE`.
- This is the decided K1 behaviour ("anything preventing reliable classification"; a missing result cannot be classified). It is not a product defect.
- The test's intent still holds: an HTF unknown is never a candidate (`candidates == []`, `preferred is None`).

**Further exposure** (diagnostic run of the five other `coordinate()`-calling modules that were not in the §6.7 focused set: 2 failed, 260 passed):
- The failure above.
- `tests/test_range_reversal_versions.py::test_different_v2_and_v3_conclusions_for_one_candle_are_distinct_linked_journal_rows` expected `BELOW_ESTIMATED_MINIMUM` and got `EVALUATION_INCOMPLETE`.
  - **Cause:** the test builds its suite by calling trend continuation with `t6_result=None`. That gives TC `not_evaluable` with no reason code and no evidence, which is a missing explanation and therefore a defect under K1/K2.
  - **Reachability:** production always passes the T6 result, so this is a hand-built path.
  - **What K2 rules out:** silencing it by adding `tc_input_unavailable` to TC's output, because K2 forbids it.

**Assessment:**
- Day 16 AC2 is **not met for the post-closure tree**.
- Gate2 (§6.6) met it for the pre-closure tree.
- Both failures are expectation conflicts between the decided K1/K2 policy and two older tests that build partial suites by hand. They were missed because the §6.7 focused set did not include `test_htf_context.py` or `test_range_reversal_versions.py`.
- Fixing them is a test-expectation change and needs a new gate. Under the gate rules that needs the user's decision, so nothing was changed.

### 6.9 Authorised legacy-test corrections and gate4: Day 16 AC2 MET (2026-12-04)

You authorised a narrowly scoped correction of the two expectations found in §6.8. The coordinator v2 policy, the missing-result defect rule, the allowlist, the strategies, the risk policy, the Phase 4 safeguards, contract v1 and the keep-alive harness are all unchanged.

**Evidence for each correction.** Both interpreters gave identical results, and for test 2 the v2 and v3 envelopes did too.

1. `test_htf_context.py::test_the_coordinator_never_treats_an_htf_unknown_as_a_candidate`
   - The suite holds only the Breakout result. Its code, `br_htf_unavailable`, is classified `input_unavailable`, so the HTF unknown itself is not a defect.
   - The defects are exactly the three missing results (TC, RR, LS: "the strategy result is missing from the suite").
   - The expectation changed from `NO_CANDIDATE` to `EVALUATION_INCOMPLETE`.
   - New assertions keep the intent and the accuracy: no candidate, no preference, the Breakout classification, and the exact defect list.
2. `test_range_reversal_versions.py::test_different_v2_and_v3_conclusions_for_one_candle_are_distinct_linked_journal_rows`
   - Trend continuation, called without T6 input, gives `not_evaluable`, reason codes `[]`, evidence `[]` and the summary `"T6 rule None: "`.
   - No allowlisted code is present and no TC1–TC6 check is marked `unavailable`, so the classification is a defect ("not evaluable without any explanation").
   - This is the brief's case 4. It is not a classification discrepancy.
   - Both state assertions changed to `EVALUATION_INCOMPLETE`: v2 (was `BELOW_ESTIMATED_MINIMUM`) and v3 (was `NO_CANDIDATE`, which would have failed next).
   - New assertions keep the intent:
     - no preference under either version;
     - the defect is exactly TC's missing explanation;
     - the Range difference stays visible (v2 candidates `[range_reversal]`, v3 `[]`);
     - v2's estimate is still below 1:2.
   - The journal part of the test (distinct linked rows, history unchanged) is unchanged and passes.

**File hashes after the change (SHA-256):**
- `tests/test_htf_context.py` `405a340e4555de0be03d95e552422446b4277676e584e771319180b837c070f0`;
- `tests/test_range_reversal_versions.py` `ed68f8180616b54730bbace55d9a1d8d23ab24c500b8e77d70eb5801c58a2614`.

Unchanged source:
- `src/johanna/strategy_coordination.py` `6de9f36c…2449eee`;
- `src/johanna/risk_engine.py` `e3f76fbb…4af04df`.

Against the gate3 tree, only these two test files differ.

**Focused verification.**
- **The two tests:** 2/2 passed on 3.13.3 and on 3.11.8.
- **Focused set:** derived mechanically this time. It is every test module that references the coordinator, the risk engine, Phase 4, the strategy suite or the journal record, plus the §6.7 set: 57 modules, browser tests excluded.

  | Python | Result |
  |---|---|
  | 3.13.3 | 2,500 passed, 1 skipped, exit 0 |
  | 3.11.8 | 2,500 passed, 1 skipped, exit 0 |

- **Other checks:** Ruff clean (258 files); contract v1 19/19 OK; 4,533 collected on both.

**Gate4.** It used the same driver, command and monitoring as gate2 and gate3, in its own directory (`p3/gate4`).

| Python | Window (UTC) | Result |
|---|---|---|
| 3.13.3 | 08:24:46–08:41:28 | **4,532 passed, 1 skipped, exit 0** (16 min 39 s) |
| 3.11.8 | 08:42:02–08:58:30 | **4,532 passed, 1 skipped, exit 0** (16 min 22 s) |

- **Pre-checks on both:** 4,533 collected; keep-alive hashes as in §6.6; tree unchanged; no `JohannaNetDiag` session; PIDs 2440 and 17908 alive.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run;
  - PIDs alive;
  - TIME_WAIT peaked at 745 (3.13.3) and 629 (3.11.8);
  - no TCP/AFD/WFP/resource-exhaustion events.
- **The skip** is the POSIX `chmod` test.

**Assessment:** Day 16 AC2 is **MET for the post-closure implementation tree** (superseded for the current tree by §6.10). Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved.

**Gate history** *(corrected 2026-12-04 after the independent source review; this paragraph previously spoke of "three consecutive clean complete gate runs", which was wrong because gate3 did not complete)*:
- **gate2** — completed and passed on both Pythons, on the pre-closure tree (§6.6);
- **gate3** — **did not complete**: it stopped at its first failure on 3.13.3 after about 8.5 minutes, and 3.11.8 was not run (§6.8). It was neither a passing run nor a complete one;
- **gate4** — completed and passed on both Pythons, on the post-closure tree (this section).

No `ERR_NO_BUFFER_SPACE` occurred in gate2, in gate3 up to its stop, or in gate4. That is evidence, not proof.

### 6.10 Final coordinator integrity correction and gate5: Day 16 AC2 MET (2026-12-04)

**Finding confirmed.** The independent source review suspected that `classify_result` classified evaluated statuses before inspecting the reason codes. That was accurate. Before the correction, `qualified` + `contract_violation`, `qualified` + `<prefix>evaluation_error`, `qualified` + an unknown code, `not_qualified` + `contract_violation` and `not_applicable` + an unknown code were all classed `evaluated`, for every strategy. Phase 4's independent scan uses the same function, so a forged or hand-built suite could reach construction. The live pipeline could not produce these shapes (the interface converts contract breaches into `not_evaluable` / `contract_violation`). The correction is described in §3.6 and §4.3.

**Final classification order** (`classify_result`):
1. unknown strategy → defect;
2. result not a mapping → defect;
3. reason codes not a list of non-empty strings → defect;
4. `contract_violation` present (any status) → defect;
5. any `…evaluation_error` code (any status) → defect;
6. any code outside the strategy's reason vocabulary (any status) → defect;
7. `qualified` without a bullish or bearish direction → defect;
8. `qualified`, `not_qualified` or `not_applicable` → evaluated;
9. any status other than `not_evaluable` → defect;
10. `not_evaluable`: any code not on the allowlist → defect;
11. allowlisted codes only → input unavailable;
12. TC only, no codes: a TC1–TC6 check with result `unavailable` in the evidence → input unavailable;
13. otherwise → defect (no explanation).

A recognised input-unavailability code never overrides a defect code in the same result.

**New tests (129, `p3c`):**

| Test | Cases | Proves |
|---|---|---|
| `test_a_defect_code_is_never_hidden_by_the_status` | 4 strategies × 11 shapes | Every defect shape (the brief's cases 1–6 and 8, plus not_qualified + error, not_applicable + another strategy's code, not_evaluable + allowlisted + error or unknown) is a defect |
| `test_valid_results_keep_their_classification` | 4 | Cases 7, 9, 10: allowlisted-only, valid evaluated and valid not_applicable results keep their class |
| `test_trend_continuation_t6_vocabulary_stays_evaluated` | 1 | TC's T6 check and veto ids (e.g. `V2_swing_context_conflict` on not_qualified) stay evaluated |
| `test_the_reason_vocabulary_is_exactly_the_registered_strategy_vocabulary` | 1 | `REASON_VOCABULARY` equals the registry's `reason_prefixes`; every allowlisted code lies inside it |
| `test_a_hidden_defect_gives_evaluation_incomplete` | 44 | Integrity incomplete, exactly that defect, `EVALUATION_INCOMPLETE`, no preference, the other qualified candidate visible but deferred |
| `test_phase4_refuses_an_authorised_candidate_carrying_a_defect_code` | 4 × 3 × {recomputed, forged-supplied} | The authorised candidate itself carrying contract_violation, evaluation_error or an unknown code is refused (`evaluation_integrity`) |
| `test_phase4_refuses_mixed_recognised_and_defect_codes` | 4 × 2 | Allowlisted + defect codes on another strategy refuse every strategy |
| `test_phase4_refuses_a_hidden_defect_even_if_the_coordinator_ignores_it` | 3 | A monkeypatched coordinator that still authorises: Phase 4's own scan refuses |

**Mutation check.** Against the pre-correction coordinator, 83 of the 129 new tests fail and all 133 earlier closure tests pass. The 46 new tests that still pass on the old code cover shapes that were already handled: `not_evaluable` mixtures, a malformed code list, the Phase 4 mixed-code case and valid results.

**Focused verification** (the §6.9 57-module set):

| Python | Result |
|---|---|
| 3.13.3 | 2,629 passed, 1 skipped, exit 0 |
| 3.11.8 | 2,629 passed, 1 skipped, exit 0 |

- Ruff check clean; Ruff format check on `src` and `tests` clean (258 files).
- Contract v1 manifest 19/19 OK.
- Against the gate4 tree (307 files), exactly 4 files differ: `strategy_coordination.py`, `test_phase3_closure.py`, `test_strategies.py` and `test_strategy_integration.py`.

**Gate5.** Same driver, command and monitoring as gate4 (`p3/gate5`). The only driver changes: the directory, the header line, and the expected collection count (4,533 → 4,662).

| Python | Window (UTC) | Result | JUnit |
|---|---|---|---|
| 3.13.3 | 09:59:16–10:14:35 | **4,661 passed, 1 skipped, exit 0** (15 min 17 s) | tests 4,662, failures 0, errors 0, skipped 1 |
| 3.11.8 | 10:15:08–10:31:28 | **4,661 passed, 1 skipped, exit 0** (16 min 11 s) | tests 4,662, failures 0, errors 0, skipped 1 |

- **Pre-checks on both:** 4,662 collected; the three keep-alive hashes unchanged; tree unchanged; no `JohannaNetDiag` session; PIDs 2440 and 17908 alive.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run (equal to the post-correction tree);
  - PIDs alive;
  - TIME_WAIT peaked at 749 (3.13.3) and 712 (3.11.8);
  - no TCP/AFD/WFP/resource-provider events. The only Resource-Exhaustion-Detector entry was id 1001, "detector started", not a warning.
- **The skip** is the POSIX `chmod` test.

**Assessment:** Day 16 AC2 is **MET for the current tree**, after the final integrity correction. Completed passing full runs: gate2 (pre-closure tree), gate4 (post-closure tree) and gate5 (current tree). Gate3 did not complete. Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved. *(Historical record as of gate5. The tree has since changed: superseded for the current tree by §6.11.)*

### 6.11 Exact reason-vocabulary correction and gate6: Day 16 AC2 MET (2026-12-04)

**Why.** The gate5 read-only review showed that prefix-only validation accepted invented in-prefix identifiers on evaluated statuses, and accepted a `qualified` result carrying codes. The correction is described in §3.6 and §4.4.

**Final classification order** (`classify_result`):
1. unknown strategy → defect;
2. result not a mapping → defect;
3. reason codes not a list of non-empty strings → defect;
4. `contract_violation` (any status) → defect;
5. any `…evaluation_error` (any status) → defect;
6. any code **not in the strategy's exact vocabulary** (any status) → defect;
7. `qualified` carrying any reason code → defect;
8. `qualified` without a bullish or bearish direction → defect;
9. `qualified`, `not_qualified` or `not_applicable` → evaluated;
10. any status other than `not_evaluable` → defect;
11. `not_evaluable`: any code not on the allowlist → defect;
12. allowlisted codes only → input unavailable;
13. TC only, no codes: a TC1–TC6 check with result `unavailable` in the evidence → input unavailable;
14. otherwise → defect.

**Tests** (`p3c`, final section: 337 tests, up from 129; module 470):

| Group | Tests | Cases | Proves |
|---|---|---|---|
| Defect shapes | `test_a_defect_code_is_never_hidden_by_the_status` | 4 × 16 | Includes in-prefix and off-prefix unknown codes; a qualified result carrying a registered code, an input-unavailability code, or several codes; another strategy's real code |
| Invented identifiers | `test_an_invented_identifier_is_a_defect_for_every_strategy_and_status` | 4 strategies × 7 codes × 4 statuses | `br_unknown_reason`, `rr_unknown_reason`, `ls_unknown_reason`, `tc_unknown_reason`, `V_UNKNOWN_REASON`, `Vanilla`, `TCxyz` are defects on every strategy and status, also beside an allowlisted code |
| Qualified results | `test_a_qualified_result_carrying_any_reason_code_is_a_defect` | 4 | Every registered code, alone, on a qualified result |
| Valid results | `test_valid_results_keep_their_classification`, `test_results_without_reason_codes_where_the_contract_allows_them`, `test_trend_continuation_t6_ids_stay_evaluated` | 6 | Every registered non-defect code stays evaluated; the allowlist stays input unavailable; TC may carry no codes; qualified results with no codes stay evaluated. The TC evidence fallback keeps its earlier test |
| Consistency | `test_vocabulary_ownership_and_the_allowlist` | 1 | Ownership, disjoint vocabularies, every code inside its registered prefixes, allowlist ⊆ vocabulary, `contract_violation` excluded |
| Consistency | `test_vocabulary_equals_module_literals_plus_interface_and_t6_codes` | 4 | Static (AST): vocabulary = module literals + interface codes + T6 ids (TC); no prefixed code built dynamically; invalidation codes registered |
| Consistency | `test_vocabulary_holds_the_interfaces_runtime_codes` | 4 | Runtime: the real interface failure boundary and HTF gate emit exactly `<prefix>evaluation_error` (defect) and `<prefix>htf_unavailable` (input unavailable) |
| Consistency | `test_tc_t6_identifiers_are_exactly_t6s_checks_and_vetoes` | 1 | Static (`setups.py`) and runtime (a real T6 evaluation): exactly the six check ids and two veto ids |
| Consistency | `test_every_code_the_strategies_emit_is_registered` | 1 | Runtime: every code emitted on the live pipeline (trusted and provisional windows) and by BR/RR/LS on all 19 labelled contexts is registered |
| Coordinator | `test_a_hidden_defect_gives_evaluation_incomplete`, `test_an_invented_in_prefix_identifier_gives_evaluation_incomplete` | 64 + 7 | `EVALUATION_INCOMPLETE`; no preference; the other candidate visible but deferred |
| Phase 4 | `test_phase4_refuses_an_authorised_candidate_carrying_a_defect_code` | 4 × 5 × {recomputed, forged-supplied} | The authorised candidate carrying a defect code, an in-prefix unknown, a registered code or an input-unavailability code |
| Phase 4 | `test_phase4_refuses_tcs_invented_identifiers` | 4 × 2 | `V_UNKNOWN_REASON`, `Vanilla`, `TCxyz`, `tc_unknown_reason`, on TC itself and refusing the breakout candidate |
| Phase 4 | `test_phase4_refuses_an_in_prefix_unknown_on_another_strategy` | 8 | An in-prefix unknown on another strategy refuses the authorised one |
| Phase 4 | `test_phase4_refuses_mixed_recognised_and_defect_codes` | 8 | Mixed allowlisted and defect codes |
| Phase 4 | `test_phase4_refuses_a_hidden_defect_even_if_the_coordinator_ignores_it` | 5 | A monkeypatched coordinator that still authorises |

All Phase 4 refusals are `evaluation_integrity`: no proposal, no sizing, no costs.

**Mutation check.** Against the gate5 (prefix-only) coordinator, 123 of these tests fail and all 133 earlier closure tests pass. Among the 112 invented-identifier cases, exactly the 21 in-prefix codes on their own strategy under an evaluated status fail. The other 91 were already defects under the prefix rule.

**Focused verification** (the §6.9 57-module set):

| Python | Result |
|---|---|
| 3.13.3 | 2,837 passed, 1 skipped, exit 0 |
| 3.11.8 | 2,837 passed, 1 skipped, exit 0 |

- Ruff check clean; Ruff format check on `src` and `tests` clean (258 files).
- Contract v1 19/19 OK.
- Against the gate5 tree (307 files), exactly 4 files differ: `strategy_coordination.py` and the three test files.

**Gate6.** Same driver, command and monitoring as gate5 (`p3/gate6`). The only driver changes: the directory, the header line, and the expected collection count (4,662 → 4,870).

| Python | Window (UTC) | Result | JUnit |
|---|---|---|---|
| 3.13.3 | 10:55:33–11:10:42 | **4,869 passed, 1 skipped, exit 0** (15 min 7 s) | tests 4,870, failures 0, errors 0, skipped 1 |
| 3.11.8 | 11:11:10–11:27:48 | **4,869 passed, 1 skipped, exit 0** (16 min 31 s) | tests 4,870, failures 0, errors 0, skipped 1 |

- **Pre-checks on both:** 4,870 collected; the three keep-alive hashes unchanged; tree unchanged; no `JohannaNetDiag` session; PIDs 2440 and 17908 alive.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run (equal to the post-correction tree);
  - PIDs alive;
  - TIME_WAIT peaked at 706 (3.13.3) and 721 (3.11.8);
  - no TCP/AFD/WFP/resource-provider events and no Resource-Exhaustion-Detector events. The Application log had only Software Protection informational entries.
- **The skip** is the POSIX `chmod` test.

**Assessment:** Day 16 AC2 is **MET for the current tree**, after the exact reason-vocabulary correction. Completed passing full runs: gate2, gate4, gate5 and gate6, each on its own tree; gate3 did not complete. Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved. *(Historical record as of gate6. The tree has since changed: superseded for the current tree by §6.12.)*

### 6.12 Gate7: E1 coordinator integrity correction: Day 16 AC2 MET (2026-12-04)

**Why.** Finding E1 of the final independent review (§3.6): a forged BR/RR/LS non-qualified result without reason codes passed the coordinator and Phase 4's scan as `evaluated`. Before the change, on the unchanged gate6 tree (equal to the gate6 snapshot), a scratch demonstration showed `CANDIDATE_FOR_PHASE4_REVIEW` beside such a result and a constructed Phase 4 proposal in all 16 forged cases.

**Classification order** (`classify_result`): unchanged from §6.11, with one step inserted after step 8: *8a. `not_qualified` or `not_applicable` with no reason code, for a strategy whose `REASON_CODES_REQUIRED` is `True` (BR, RR, LS) → defect.*

**Tests** (`p3c`, new Gate7 section: 71 tests; module 470 → 541):

| Group | Tests | Cases | Proves |
|---|---|---|---|
| Contract alignment | `test_reason_codes_required_mirrors_the_interface_and_the_modules` | 1 | The table equals the interface registry and each module's `REASON_CODES_REQUIRED` |
| Every strategy and status, no codes | `test_each_strategy_and_status_without_reason_codes` | 4 × 4 | Qualified: evaluated. `not_evaluable`: defect (unchanged). TC `not_qualified` / `not_applicable`: evaluated (legitimate). BR/RR/LS `not_qualified` / `not_applicable`: defect |
| Other fields | `test_a_missing_reason_code_is_not_rescued_by_other_fields` | 3 | An applicability reason, evidence (including TC's unavailable-check fallback), an invalidation block or a summary do not replace the code |
| Malformed fields | `test_missing_or_malformed_reason_code_fields_are_defects` | 4 × 2 | Absent key, `None`, `""`, a tuple, a mapping, `[None]`, `[""]` |
| Valid controls | `test_registered_explanations_keep_non_qualified_results_evaluated` | 4 | Every registered non-defect, non-allowlisted code on both statuses stays evaluated |
| Earlier rules preserved | `test_e1_preserves_the_earlier_defect_rules`, `test_e1_preserves_the_tc_allowlist_and_evidence_fallback` | 4 + 1 | `contract_violation`, evaluation errors, in-prefix unknowns, mixed allowlisted + defect codes, qualified with codes, the allowlist, the eight T6 ids and the evidence fallback |
| Runtime | `test_the_interface_and_the_coordinator_agree_on_a_no_code_result` | 3 | On every labelled non-qualified BR/RR/LS context through the real interface: the genuine result is evaluated; the interface turns it without codes into `contract_violation`; the same result bypassing the interface is a defect |
| Coordinator | `test_a_missing_explanation_gives_evaluation_incomplete`, `test_a_missing_explanation_overrides_no_candidate_and_conflict`, `test_a_tc_result_without_codes_does_not_block_another_candidate`, `test_a_missing_explanation_inserted_after_real_strategy_construction` | 6 + 3 + 1 + 1 | `EVALUATION_INCOMPLETE` over a preference, `NO_CANDIDATE` and a conflict; candidate visible but deferred; TC no-code does not block; insertion into the live pipeline's genuine suite |
| Phase 4 | `test_phase4_refuses_beside_a_forged_result_without_an_explanation` | 4 × 2 × {recomputed, forged-supplied} | The forged result inserted into the analysis's genuine suite; the forged supplied coordination still claims a complete evaluation and the authorised candidate |
| Phase 4 | `test_phase4_refuses_a_missing_explanation_even_if_the_coordinator_ignores_it` | 2 | A monkeypatched coordinator returning the benign authorisation, and a supplied integrity block altered to claim completeness |
| Phase 4 control | `test_phase4_still_constructs_beside_a_legitimate_tc_result_without_codes` | 2 | A legitimate TC no-code result does not block construction |

All Phase 4 refusals are `evaluation_integrity`: no proposal, no sizing, no costs.

**Mutation check.** Against the gate6 coordinator (given only the `REASON_CODES_REQUIRED` table, so the module imports), 40 tests fail, all of them E1 adversarial cases. The other 501 closure tests, including every earlier test and every legitimate-result control, pass on both coordinators.

**Focused verification** (the §6.9 57-module set):

| Python | Result |
|---|---|
| 3.13.3 | 2,908 passed, 1 skipped, exit 0 |
| 3.11.8 | 2,908 passed, 1 skipped, exit 0 |

- Ruff check clean; Ruff format check on `src` and `tests` clean (258 files).
- Contract v1 19/19 OK.
- Against the gate6 tree (307 files), exactly 2 files differ: `strategy_coordination.py` and `test_phase3_closure.py`.

**Gate7.** Same driver, command and monitoring as gate6 (`p3/gate7`). The only driver changes: the directory, the header line, and the expected collection count (4,870 → 4,941).

| Python | Window (UTC) | Result | JUnit |
|---|---|---|---|
| 3.13.3 | 12:05:39–12:20:50 | **4,940 passed, 1 skipped, exit 0** (15 min 9 s) | tests 4,941, failures 0, errors 0, skipped 1 |
| 3.11.8 | 12:21:17–12:38:16 | **4,940 passed, 1 skipped, exit 0** (16 min 53 s) | tests 4,941, failures 0, errors 0, skipped 1 |

- **Pre-checks on both:** 4,941 collected; the three keep-alive hashes unchanged; tree unchanged; no `JohannaNetDiag` session; PIDs 2440 and 17908 alive.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run (equal to the post-correction tree);
  - PIDs alive;
  - TIME_WAIT peaked at 716 (3.13.3) and 677 (3.11.8);
  - no TCP/AFD/WFP/resource-provider events and no Resource-Exhaustion-Detector events; the Application log was empty. The System log had IsolatedUserMode informational entries and one Volsnap error (id 35, 12:36:17 UTC: shadow copy storage on C: failed to grow), which is a disk shadow-copy event, not a network or test event.
- **The skip** is the POSIX `chmod` test.

**Assessment:** Day 16 AC2 is **MET for the current tree**, after the E1 correction. Completed passing full runs: gate2, gate4, gate5, gate6 and gate7, each on its own tree; gate3 did not complete. Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved. *(Historical record as of gate7. The tree has since changed with Gate8: see §6.13 for the current tree.)*

### 6.13 Gate8: full strategy-result integrity and genuine end-to-end paths: Day 16 AC2 MET (2026-12-04)

**Why.** This gate implements K1 as clarified by the user (§3.6). Before Gate8, a forged result whose identity, version, invalidation, applicability or candidate contradicted the contract was classed `evaluated` whenever its status and reason codes were consistent, and Phase 4 constructed beside it or from it. Mutant M1 below confirms this: on the Gate7 risk engine the same forgeries fail the new refusal tests.

**Tests** (`tests/test_phase3_result_integrity.py`, new, 428 tests):

| Group | Tests | Cases | Proves |
|---|---|---|---|
| Genuine end to end | `test_genuine_end_to_end_strategy_to_phase4` | BR, RR, LS | See the next table |
| Genuine, tampered | `test_a_tampered_genuine_result_is_refused_end_to_end` | 3 | The same genuine analysis with one candidate field altered in transit is refused |
| Genuine records | `test_every_genuine_record_satisfies_the_contract` | 4 | Every genuine record passes with no errors (`REAL_BUY`, `REAL_SELL`, both envelopes, the three end-to-end analyses), and the check leaves their class unchanged |
| Coordinator, direct | `test_coordinator_direct_contract_check_rejects_the_forgery` | 4 strategies × 33 forgeries | Without the check the reason-code class is unchanged; with it, a defect naming the contract, and `coordinate` gives `EVALUATION_INCOMPLETE` with no preference |
| Phase 4, forged in the suite | `test_phase4_refuses_a_forged_result_the_supplied_coordination_authorises` | 4 × 33 | The forged result is inserted into the supplied suite; the supplied coordination still claims completeness and authorises the candidate; refused |
| Phase 4, regenerated coordination | `test_phase4_refuses_with_a_regenerated_coordination` | 4 × 6 | The forger re-runs the reason-code coordinator, so the supplied coordination is self-consistent and authorising; refused |
| Phase 4, altered integrity block | `test_phase4_refuses_with_an_altered_integrity_block` | 4 × 6 | The supplied integrity block claims completeness and the authorisation; refused |
| Phase 4, monkeypatched coordinator | `test_phase4_refuses_with_a_monkeypatched_coordinator` | 4 × 6 | A coordinator that always returns the genuine authorisation; refused |
| Phase 4, another result forged | `test_phase4_refuses_the_authorised_candidate_beside_another_forged_result` | 4 × 5 | The requested result is genuine, another strategy's non-qualified result is forged; refused |
| Non-qualified forgeries | `test_forged_non_qualified_results_are_defects`, `test_a_not_applicable_result_claiming_applicability_is_a_defect`, `test_the_genuine_non_qualified_sample_covers_every_status_emitted` | 5 + 1 + 1 | On every genuine non-qualified record: `not_invalidated`, invalidated without reasons, a carried candidate, a foreign id, version 99; RR `not_applicable` claiming applicability |
| Reason-code defects | `test_reason_code_defects_keep_their_own_reason_with_the_contract_check` | 4 | Unknown codes, `contract_violation`, evaluation errors, qualified with codes and qualified without a direction stay defects with their own reason |
| TC cross-check | `test_phase4_refuses_a_tc_suite_result_contradicting_the_t6_opportunity` | 1 | A contract-consistent but re-directed TC suite result is refused |
| Controls | `test_control_the_existing_tc_proposal_path`, `…tc_no_code_not_qualified_does_not_block`, `…tc_recognised_input_unavailability_does_not_block`, `…tc_evidence_fallback_stays_input_unavailable`, `…rr_not_applicable_rr_no_range`, `…genuine_qualified_results_are_evaluated` | 1 + 3 + 30 + 1 + 1 + 3 | The TC qualified no-code proposal is approved. TC no-code `not_qualified`, every TC allowlisted code (all 10, including the eight T6 ids) and the TC evidence fallback do not block genuine BR/RR/LS proposals. RR `rr_no_range` is evaluated. Genuine qualified results are evaluated |
| The check itself | `test_the_contract_check_never_raises_and_rejects_garbage`, `test_a_failing_contract_check_fails_closed`, `test_versions_are_unchanged` | 9 + 1 + 1 | Never raises, does not modify its input, rejects garbage; a raising check is a defect; coordinator 2 / classification 1 |

Every Phase 4 refusal asserts `REJECTED`, check `evaluation_integrity`, and no proposal, sizing or costs.

**The 33 qualified forgeries:**

| Category | Forgeries |
|---|---|
| Identity | Another strategy's id; a whole genuine result of another strategy, consistently re-timed, under the wrong key (only the suite-key rule reveals it); an unknown id; a missing id; a wrong name |
| Version | 99; missing; boolean; `strategy_ref` mismatch; parameter set; contract version; context version |
| Invalidation | `invalidated`, `not_formed`, `not_assessed`, missing |
| Applicability | `False`, `None`, `"yes"`, missing |
| Candidate | Missing; id altered; direction; strategy; reference price; level; `valid` false; malformed |
| Other contract fields | Timestamps; untrusted data; no evidence; failed evidence; no dependencies |

**Genuine end-to-end paths (BR, RR, LS separately).** Each test:
1. Runs the real `MarketAnalysisService` on a synthetic plain-trend snapshot ending at the labelled context's candle. This is a genuine T6 analysis: rule R6, TC `not_qualified` because TC6 has no structural target, trusted, unambiguous bias.
2. Replaces only `build_context`, with the labelled context. Everything else is the production code: the real strategy module via `evaluate_strategy`, `validate_result`, the suite, and the service's coordination.
3. Observes `validate_result` running, by wrapping it without replacing it. Every one of the four results passes with no errors, including `(sid, qualified, [])`.
4. Asserts the result's registry version, `strategy_ref`, applicability `True`, `not_invalidated` state, a candidate with a matching content id and evidence that is not the fixture item. `validate_result` and `result_integrity_errors` both return no errors.
5. Checks the service's coordination and `coordinate(suite, result_integrity_errors)` both give `CANDIDATE_FOR_PHASE4_REVIEW` with `preferred` equal to the strategy.
6. Runs Phase 4 at a pinned instant with synthetic verified cost terms, observing that its integrity scan checks all four results and finds nothing. The result is `APPROVED_FOR_MANUAL_REVIEW`, authorised.
7. Rebuilds the proposal independently: entry at ask or bid, the stop beyond the record's own reference by 0.25 × ATR14 rounded away from entry, the target at the record's level edge rounded toward entry, gross ≥ 2.

| Strategy | Direction | Labelled scenario | Coordinator estimate | Phase 4 gross R:R |
|---|---|---|---|---|
| Breakout and retest | Bullish | `breakout_spec()`, resistance 1.1048–1.1050 plus the next resistance 1.1120–1.1122 | 2.81 | 2.681 |
| Range reversal | Bullish | `range_spec()`, support 1.0998–1.1000, opposing boundary 1.1053–1.1055, ranging | 2.30 | 2.175 |
| Liquidity sweep | Bearish | `sweep_spec()`, swept resistance 1.1048–1.1050, next support 1.0950–1.0952 | 2.40 | 2.415 |

With the fixtures' default target levels, all three strategies qualified, but the coordinator correctly gave `BELOW_ESTIMATED_MINIMUM` (BR 1.73, RR 1.52, LS 1.08). The target levels above are test values placed further out; no strategy, parameter or minimum changed. *Limitation (corrected at Gate9 after the Gate8 independent review; the previous wording understated it):*
- The strategy context is supplied and labelled (`strategy_fixtures`), not generated by `build_context` from the same bars as the paired T6 analysis. It shares only the symbol and the candle time.
- Its price is about 1,300 pips from the paired T6 bars: about 1.10 against a T6 EMA50 of about 1.235 for BR and RR, and about 1.10 against about 0.965 for LS.
- Its ATR (0.0010) differs from the T6 ATR14 (about 0.000887).
- The Phase 4 quotes are set at the context's price. The coordinator's estimate therefore uses the context's price and ATR, while Phase 4 uses the quotes and the T6 ATR.
- The target levels were deliberately placed further out in the synthetic contexts to meet the existing gross 1:2 requirement. No strategy, parameter, risk policy or assertion was changed to achieve this.

These tests therefore establish **strategy-to-Phase 4 integration**: the real module, the interface's validation, the suite, the coordinator, Phase 4's integrity scan and its construction. They do **not** establish same-market integration from market data to proposal (§7).

**Mutation check** (new file only, against mutant source trees in the scratchpad):

| Mutant | Failed | Passed | Which tests fail |
|---|---|---|---|
| M1: Gate7 `risk_engine.py` (no contract check at Phase 4) | 231 | 197 | Every Phase 4 refusal and the TC cross-check. The genuine end-to-end tests also fail, because they assert the scan ran |
| M2: coordinator ignores `contract_check` | 369 | 59 | Every coordinator-direct test and every Phase 4 refusal |
| M3: `result_integrity_errors` without the suite-key and applicability rules | 64 | 364 | Exactly the applicability forgeries and the swapped-record forgery |

The legitimate controls pass on every mutant.

**Focused verification** (the 57-module set plus the new file):

| Python | Result |
|---|---|
| 3.13.3 | 3,336 passed, 1 skipped, exit 0 |
| 3.11.8 | 3,336 passed, 1 skipped, exit 0 |

- Ruff check and format check clean on `src` and `tests` (259 files).
- Contract v1 19/19 hashes OK. Strategy modules, parameters, `strategy_contract.py`, `strategies.py` and `market_analysis.py` are unchanged.
- Against the Gate7 tree, exactly 8 files differ: the 7 in §4.6 plus the new test file. Line endings preserved.

**Gate8.** Same driver, command and monitoring as gate7 (`p3/gate8`). The only driver changes: the directory, the header line, and the expected collection count (4,941 → 5,369).

| Python | Window (UTC) | Result | JUnit |
|---|---|---|---|
| 3.13.3 | 13:54:09–14:11:03 | **5,368 passed, 1 skipped, exit 0** (16 min 52 s) | tests 5,369, failures 0, errors 0, skipped 1 |
| 3.11.8 | 14:11:33–14:28:48 | **5,368 passed, 1 skipped, exit 0** (17 min 8 s) | tests 5,369, failures 0, errors 0, skipped 1 |

- **Pre-checks on both:** 5,369 collected; the three keep-alive hashes unchanged; tree unchanged; no `JohannaNetDiag` session; no netsh trace; PIDs 2440 and 17908 alive. They were only read, never touched.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run (equal to the post-correction tree);
  - PIDs alive;
  - TIME_WAIT peaked at 675 (3.13.3) and 602 (3.11.8);
  - no TCP/AFD/WFP/resource-provider events and no Resource-Exhaustion-Detector events. The System log had IsolatedUserMode and Configuration-Change-Monitor informational entries; the Application log had three informational entries during 3.11.8 (igccservice, Software Protection).
- **The skip** is the POSIX `chmod` test.

**Assessment (as of gate8):** Day 16 AC2 was **MET for the gate8 tree**: the tree after Gate8's result-integrity correction and before Gate9. Completed passing full runs: gate2, gate4, gate5, gate6, gate7 and gate8, each on its own tree; gate3 did not complete. Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved. *(Historical record as of gate8; this is not the current tree.)*
- **Gate8 (this section):** result integrity. Each result must be consistent with the shared strategy-result contract (identity, version, invalidation, applicability, candidate).
- **Gate9 (§6.14):** market-analysis binding. Each result must also belong to the exact analysis it is evaluated in (symbol, timeframe, `as_of_utc`, context id). This closes the Gate8 independent review's F1. Gate9 met Day 16 AC2 on both Pythons for the current tree (§6.14).
- **Remaining limitations (§7):** the F2 end-to-end context limitation (corrected above), F3 (TC suite level not cross-checked with T6 TC6), consistency rather than authenticity, and the Gate9 remaining limits.

### 6.14 Gate9: market-analysis binding: Day 16 AC2 MET (2026-12-04)

**Why.** The Gate8 independent review (verdict B) found F1: a strategy result consistently re-labelled with another symbol, timeframe or context id still satisfied the strategy-result contract, so Phase 4 could construct beside (or from) a result that did not belong to the analysis. The user approved this K1 clarification on 2026-12-04:

> "A strategy result must be internally consistent with its strategy contract and must belong to the exact market-analysis context in which it is evaluated. A mismatch in symbol, timeframe, relevant timestamp or context identity is an integrity defect. Phase4 must reject it before proposal construction."

**The check.** `analysis_binding_errors(result, analysis)` in `src/johanna/analysis/strategy_interface.py` (fields in `ANALYSIS_BINDING_FIELDS`). It is pure and never raises; an empty list means bound.

| Result field | Must equal exactly | Authoritative value at Phase 4 |
|---|---|---|
| `symbol` | analysis `symbol` | the T6 result's `symbol` |
| `timeframe` | analysis `timeframe` | the T6 result's `timeframe` |
| `as_of_utc` | analysis `as_of_utc` | the T6 result's `as_of_utc` (the suite's `snapshot_id` and `as_of_utc` are bound to the T6 result immediately before the scan) |
| `market_context_ref.context_id` | analysis `context_id` | the suite's `context_id` |

- *Timestamps.* Exact string comparison of the canonical `YYYY-MM-DDTHH:MM:SSZ` form. That is the semantics every existing `as_of_utc` comparison already uses (the interface's foreign-context check, Phase 4's suite and same-candle checks). The authoritative `as_of_utc` must also parse as a UTC instant (`features.parse_utc`). Another serialisation of the same instant (`+00:00`), a naive time and a malformed string are refused.
- *Fails closed.* An authoritative value that is missing, not a non-empty string or (for `as_of_utc`) not parseable is an error, even when the result repeats it. A non-object result, a non-object `market_context_ref`, a missing or wrongly typed field, and an exception while reading a hostile object are all errors.

**Where it runs (Phase 4 ordering).** In `risk_engine._coordination_blocks`, inside the existing `evaluation_integrity` scan:
1. suite present and available;
2. suite `snapshot_id` and `as_of_utc` equal the T6 result's;
3. coordination recomputed from the suite;
4. **scan: for every result, binding errors (Gate9) plus contract errors (Gate8)**;
5. trend-continuation direction cross-check;
6. supplied-coordination comparison;
7. state checks, then construction.

A binding defect in any of the four results refuses every strategy before construction: `REJECTED`, check `evaluation_integrity`, no proposal, sizing or costs. The scan does not rely on the supplied coordination, its integrity block or the coordinator's classification. Coordinator v2, classification v1, `market_analysis.py`, contract v1 (19/19) and every strategy module, version and parameter are unchanged (§4.7).

**Tests** (`tests/test_phase3_analysis_binding.py`, new, 323 tests). The 19 forgery cases are:
- symbol: another symbol (`GBPUSD`), lower case, broker symbol (`EURUSDc`), missing, `None`, a number;
- timeframe: `M15`, `H4`, missing, `None`;
- `as_of_utc`: another instant (−1 h), the same instant as `+00:00`, missing, malformed, naive;
- context id: foreign, missing, a number, a malformed reference.

Each forged record is otherwise kept consistent with its contract (`timestamps` and the candidate are rebuilt), and for the 8 wholly consistent cases the test asserts that `result_integrity_errors` finds nothing. Only the binding can reveal them.

| Group | Test | Count | Proves |
|---|---|---|---|
| Genuine records | `test_every_genuine_record_is_bound_to_its_analysis` | 8 | Every record of `REAL_BUY`, `REAL_SELL`, the `envelope` variants (including USDJPY) and the three genuine end-to-end analyses is bound, with no errors |
| Field set | `test_the_binding_fields_are_the_four_the_user_named` | 1 | Exactly symbol, timeframe, `as_of_utc`, context id |
| Unit, each forgery | `test_each_mismatch_is_a_binding_error` | 4 × 19 | Each forgery is a binding error naming its field |
| Unit, bad analysis value | `test_an_unverifiable_analysis_value_fails_closed`, `test_a_malformed_analysis_timestamp_fails_closed_even_if_the_result_repeats_it` | 16 + 3 | A missing or malformed authoritative value fails closed |
| Unit, robustness | `test_the_binding_never_raises_and_does_not_modify_its_inputs`, `test_a_hostile_result_object_fails_closed` | 7 + 1 | Never raises, does not modify its inputs, fails closed on garbage |
| Phase 4, requested result | `test_phase4_refuses_a_result_from_another_analysis` | 4 × 19 | The supplied coordination still claims completeness and authorises the candidate; refused before construction |
| Phase 4, another strategy's result | `test_phase4_refuses_when_another_strategys_result_is_from_another_analysis` | 4 × 19 | The requested result is genuine and authorised; a non-preferred result is forged; refused |
| Phase 4, regenerated coordination | `test_phase4_refuses_with_a_regenerated_coordination` | 16 | Self-consistent, authorising supplied coordination; refused |
| Phase 4, altered integrity block | `test_phase4_refuses_with_an_altered_integrity_block` | 16 | The supplied integrity block claims completeness; refused |
| Phase 4, monkeypatched coordinator | `test_phase4_refuses_with_a_monkeypatched_coordinator` | 16 | A coordinator that always returns the genuine authorisation; refused |
| Phase 4, wholly consistent donor | `test_a_wholly_consistent_result_from_another_analysis_is_refused` | 3 | A genuine qualified BR/RR/LS result carrying another analysis's context id, consistently re-labelled to this analysis's symbol, timeframe and candle with its candidate rebuilt, so the contract accepts it (asserted), and the coordination regenerated; refused, the reason naming `market_context_ref.context_id` |
| Controls | `test_control_phase4_binds_every_genuine_result_and_constructs` | 4 | TC, BR, RR and LS genuine authorised paths: the binding is observed running on every result and finding nothing; Phase 4 approves |
| Controls | `test_control_a_correctly_bound_analysis_for_another_symbol_still_constructs` | 2 | See G9R-L3 below: binding acceptance only |
| Controls | `test_control_an_unavailable_context_is_refused_before_the_scan_as_before` | 1 | A genuine R2 analysis is refused before the scan exactly as before (TC `t6_candidate`; BR/RR/LS `strategy_candidate`) |
| Controls | `test_control_the_existing_tc_proposal_path_is_unchanged` | 1 | The existing TC proposal path is unchanged |

Every Phase 4 refusal asserts `REJECTED`, no proposal, sizing or costs, and (outside the G9R-L2 cases) check `evaluation_integrity` with a reason naming the forged strategy. The requested-result and other-strategy tests also assert that the reason says "analysis binding" and names the field. During development the new file first failed 4 tests because of bugs in the tests themselves (fixed; not product defects), then passed 323 (`p3/gate9/new1.log`, `new2.log`). The independent review also checked several fields forged at once, outside the suite, with an in-memory probe: the unit check returned all four errors, and Phase 4 refused at `evaluation_integrity` for each strategy and for a forged non-preferred result.

**Fixtures.** Two fixtures that re-labelled an analysis without re-labelling its records were corrected (`bind_record`); no assertion changed (§4.7).

**Mutation check** (new file only, mutant source trees in the scratchpad, `p3/gate9/mut_b*.log`):

| Mutant | Failed | Passed | Which tests fail |
|---|---|---|---|
| B0: Gate8 `risk_engine.py` (no binding at Phase 4) | 192 | 131 | Every Phase 4 refusal reached by the scan (61 of the 76 requested-result cases, all 76 other-strategy cases, all 48 variant cases, the 3 donor cases) and the 4 binding-spy controls; the unit tests pass, because the function itself exists |
| B1: symbol not checked | 88 | 235 | Only symbol cases |
| B2: timeframe not checked | 64 | 259 | Only timeframe cases |
| B3: `as_of_utc` not checked | 64 | 259 | Only `as_of_utc` cases, including the 3 malformed-timestamp tests; in the requested-result test only TC's 5 cases (see G9R-L2) |
| B4: context id not checked | 67 | 256 | Only context-id cases, including the 3 donor tests |

There were no import or collection errors. Each field's check is necessary for its own tests.

**Focused regression** (59 modules, `p3/gate9/focus_files.txt`, on the final Gate9 tree):

| Python | Result | Log |
|---|---|---|
| 3.13.3 | **3,659 passed, 1 skipped, exit 0** (7 min 54 s) | `p3/gate9/focus_.venv.log` |
| 3.11.8 | **3,659 passed, 1 skipped, exit 0** (8 min 39 s) | `p3/gate9/focus_.venv311.log` |

Ruff check and `ruff format --check` are clean on the five changed files.

**Full regression (gate9, `p3/gate9/gate.sh`; `pytest -q -p no:cacheprovider -x -rfEs tests --junitxml=... --durations=25`; 3.11.8 runs only if 3.13.3 is fully clean):**

| Python | Window (UTC, 2026-12-04) | Result | junit |
|---|---|---|---|
| 3.13.3 | 18:02:08–18:27:36 | **5,691 passed, 1 skipped, exit 0** (25 min 24 s) | tests 5,692, failures 0, errors 0, skipped 1 |
| 3.11.8 | 18:28:16–18:56:43 | **5,691 passed, 1 skipped, exit 0** (28 min 14 s) | tests 5,692, failures 0, errors 0, skipped 1 |

- **Pre-checks on both:** 5,692 collected; the three keep-alive hashes unchanged; tree unchanged since the gate start; no `JohannaNetDiag` session; no netsh trace; PIDs 2440 and 17908 alive. They were only read, never touched.
- **During and after:**
  - zero `ERR_NO_BUFFER_SPACE`;
  - tree unchanged after each run (equal to the gate-start snapshot, which is the reviewed Gate9 tree);
  - PIDs alive;
  - TIME_WAIT peaked at 499 (3.13.3) and 487 (3.11.8);
  - no TCP/AFD/WFP/resource-provider events and no Resource-Exhaustion-Detector events. The System log had IsolatedUserMode and Configuration-Change-Monitor informational entries, and during 3.11.8 one Kernel-Processor-Power warning (processor speed limited by system firmware); the Application log had Software Protection informational entries.
- **The skip** is the POSIX `chmod` test.
- **Documentation written during the run.** The documentation closure (this section, the D16-AC2 row, the status banner, register row 38) was written while the run was in progress. Only `docs/` changed, which the driver does not snapshot; `src/`, `tests/` and `scripts/` were verified byte-identical to the gate-start snapshot before and after those edits.
- **Test docstring changed after the run (G9R-L1).** The module docstring of `tests/test_phase3_result_integrity.py` was corrected **after** both runs had completed (the driver would otherwise have stopped before 3.11.8 on a changed tree). It now states that the end-to-end context is supplied and labelled, about 1,300 pips from the paired T6 bars, with a different ATR, and that the tests show strategy-to-Phase 4 integration only. The change is docstring-only: the file's AST with every docstring removed is identical before and after (`bdfb4474…`), 428 tests are still collected, Ruff check and format check are clean, and it is LF as before. Executable test content is therefore exactly what the full regression ran; the file's hash differs from the gate-start snapshot only because of the docstring (`6289d7fc…` → `833bec29…`).

**Independent review (read-only, 2026-12-04).** It verified F1's correctness, the timestamp semantics, the Phase 4 ordering and the nine bypass cases, the fixture changes, the test quality, the mutation evidence and scope preservation (tree hashes). It found no code defect and gave verdict C, *not yet ready*, only because of incomplete documentation and the pending full regression. Both have since been closed (this section and the related rows; the full regression above). It made no acceptance decision. Its disclosures:
- **G9R-L2 (Low).** For BR, RR and LS, a forged `as_of_utc` in the *requested* record is refused first by Phase 4's existing same-candle check (`strategy_candidate`), so that test accepts either check. The binding of `as_of_utc` is demonstrated directly for TC's requested record and, for all four strategies, through the other-strategy (victim) tests, the three bypass variants and the unit tests. Mutant B3 confirms it.
- **G9R-L3 (Low).** `test_control_a_correctly_bound_analysis_for_another_symbol_still_constructs` (GBPUSD, USDJPY) establishes only that correctly re-labelled records **pass the market-analysis binding check**. Despite its name, it does **not** run Phase 4 and does not establish that Phase 4 approves that analysis. The Phase 4 approval evidence is `test_control_phase4_binds_every_genuine_result_and_constructs`. The test was not renamed or changed.
- **G9R-I1 (Informational; later hardening).** Requested versus analysis identity: Phase 4 binds results to the analysis it receives. It does not compare that analysis's own symbol and timeframe with the requested ones. In production they match by construction (`RiskService` requests the analysis for exactly the requested symbol and timeframe, and shadow `assess` passes the envelope obtained for them), but test stubs deliberately pair them differently. This is a separate, deferred Phase 4 hardening item (register row 38), not part of the F1 correction.
- **G9R-I2 (Informational).** The suite's `context_id` is not independently recomputed. Timestamps must match the canonical serialisation exactly. Unavailable contexts fail closed at the binding but are refused before the scan in any case (§7).

The Gate8 review's F2 correction is in §6.13 and §7, and its F3 (TC suite level not cross-checked with T6 TC6) remains a documented defence-in-depth limit (§7).

- **G9R-L1 (Low).** The Gate8 test module's docstring understated the F2 limitation. Corrected after the full regression (docstring only; see above).

**Assessment:** Day 16 AC2 is **MET for the current tree**, after Gate9: completed passing full runs gate2, gate4, gate5, gate6, gate7, gate8 and gate9, each on its own tree; gate3 did not complete. Gate9's market-analysis binding is implemented, tested and independently reviewed. Residual risk: `ERR_NO_BUFFER_SPACE` is not permanently resolved. Phase 3 remains **NOT ACCEPTED**: acceptance is the user's decision.

### 6.15 G9R-I1: analysis bound to the request (2026-12-08, later hardening; after Phase 3 acceptance)

**Context.** Phase 3 was accepted by the user on 4 December 2026 (DD-34) with G9R-I1 carried as an accepted limitation ("later hardening"). The 7 December handover (R2) authorised confirming and fixing it. This is a post-acceptance hardening change; it does not reopen the accepted Phase 3 scope and changes no strategy, version, parameter, coordinator rule, cost term or risk-policy value.

**Gap confirmed in source.** Gate9 binds every strategy result to the T6 result it is filed in, but nothing compared that T6 result (or its envelope) with the requested market. `RiskService.proposal` requests the analysis for exactly the requested pair and timeframe, but `RiskService.assess` (decision cycle, shadow) receives the analysis from its caller. A mutation test shows the gap was real: a GBPUSD analysis consistently re-labelled through the suite and every record (so Gate8 and Gate9 accept it), requested as EURUSD, reached `APPROVED_FOR_MANUAL_REVIEW` with the check disabled (`test_without_the_check_the_foreign_analysis_would_be_approved`).

**Correction.** `risk_engine._analysis_identity_blocks` (check `analysis_identity`, area `data`, category `INPUT_UNAVAILABLE`):
- the envelope's and the T6 result's `symbol` and `timeframe` must equal the requested internal pair and timeframe exactly (no case folding);
- a contradiction is `failed` (REJECTED); a missing, empty or non-string identity is `unverified` (fail closed); a contradiction is reported in preference to a missing field;
- it runs after `analysis_fresh` and `analysis_timeframe` (a request whose own timeframe has no candle length is still refused by `analysis_timeframe` first) and before every strategy branch, coordination, construction and sizing; a passing check is recorded.

~~`RISK_ENGINE_VERSION` stays 8, following the Gate8/Gate9 precedent.~~ **Superseded 2026-12-09 (F6): `RISK_ENGINE_VERSION` is now 9** (see the F6 paragraph below). All production callers were checked: the decision cycle analyses the resolved pair and `assess` resolves the same pair; shadow iterates pair keys and already checks envelope identity itself; `RiskInputs` is constructed only in `RiskService`.

**Tests.** `tests/test_g9r_i1_analysis_identity.py` (38): genuine pass (pair and broker-symbol requests), consistent foreign symbol/timeframe analyses refused before coordination with nothing constructed, the mutation test, `assess` for all four strategies, single-field contradictions in envelope or result, exact comparison, missing/malformed values (unverified), precedence, and an unavailable analysis unchanged.

**Fixture corrections (test defects exposed by the new invariant, no assertion weakened).** As this document recorded (§7, Gate9 limits), some tests paired an analysis of one market with a request for another:
- `tests/risk_fixtures.envelope` gained `timeframe=`, which re-labels the envelope, T6 result, suite and records consistently, exactly as `symbol=` already did;
- `tests/test_p628_phase4_targets.py` (24 parametrised cases) now builds the analysis for the requested H4/D1 timeframe;
- `tests/test_risk_engine.py::test_gbpusd_sell_uses_the_bid_and_mirrored_levels` and two `tests/test_risk_corrections.py` tests now pass a GBPUSD analysis for their GBPUSD request.
- `tests/test_p6_corrective.py`: `test_h2_engine_counts_the_d1_entry_window_deterministically` now supplies a D1 analysis for its D1 request, and `test_m1_three_instrument_record_works_for_every_instrument_in_the_engine` a GBPUSD analysis for its GBPUSD request (found by the first full 3.13 run on the modified tree).

In total 29 existing tests were corrected this way; every one had paired an analysis of one market with a request for another, and every assertion is unchanged.

**Independent review (D2b, 2026-12-08).** A separate reviewer gave verdict B (minor findings only): no false refusal on any production path (callers traced: the proposal API, the decision cycle and shadow evaluation), and no bypass. Fixes:
- F1: on an identity refusal, `_setup` now drops the foreign analysis's `setup` evidence, so nothing from another market is journaled under the request.
- F4: added mutation tests (timeframe-only, and the assess path for all four strategies) and exact-comparison cases (whitespace and case variants are contradictions). The file now holds 43 tests.

Open items:
- F2 (category fallback, consistent with `analysis_timeframe`) and F3 (non-deciding labels are not identity-checked) are recorded as limitations.
- F6 was resolved on 2026-12-09 under the closure directive (below).

**F6 — version decision (2026-12-09): `RISK_ENGINE_VERSION` 8 → 9.**
- **Behaviour:** the function's output changes for a defined class of inputs. An envelope or T6 result labelled with another symbol or timeframe, or carrying a contradicting snapshot or broker symbol, was constructible and approvable under v8 (proven by the mutation tests) and is REJECTED under v9. A missing identity is UNVERIFIED. The refused result also lost its `setup` block (F1).
- **Precedent:** v6 (D-1) and v7 (H-1) were bumped for adding a class of refusal. The Gate8/Gate9 "no bump" precedent cited on 2026-12-08 cannot be established from history (same commit as the v7→v8 bump), so it does not justify keeping 8.
- **Decision identity:** the version is part of every risk result, the shadow `dedup_key` (`|r9`), the `risk_version` column and the replay configuration fingerprint. Recording v8 for v9 behaviour would misattribute results.
- **Re-keying consequence (verified):** shadow scheduling resumes after the latest recorded window close per symbol and timeframe, whatever the version (`_ensure_windows`). No window recorded under r8 is re-created or re-evaluated, r8 rows keep `risk_version` 8, and only windows after deployment carry r9. Test: `test_shadow_evaluation.py::test_a_risk_version_change_never_re_creates_recorded_windows`. Analyses spanning the change should split by `risk_version`.
- **Replay:** the experiment configuration fingerprint changes. No canonical registration exists (D11 pending), so nothing registered is affected.
- **Tests and compatibility:** three version pins updated (`test_p62a_risk`, `test_p7_api_persistence`, `test_p7_risk_intelligence`). The journal CHECK (`risk_engine_version >= 2`) is satisfied; no migration.

**F3 — related identity consistency (2026-12-09).** Where both are present, the envelope's `snapshot.snapshot_id` must equal the T6 result's `inputs.snapshot_id`. The T6 result's `broker_symbol` must equal the instrument's broker symbol. A contradiction is an `analysis_identity` failure, which also removes the earlier possibility that the displayed setup snapshot differed from the analysed one. Absent values are not compared.
- Production envelopes satisfy both: market analysis builds the snapshot summary and the T6 inputs from the same snapshot.
- One fixture defect was found and corrected: `risk_fixtures.envelope(symbol=…)` did not relabel `result.broker_symbol`.
- 4 new tests (47 at that point); after the final-review fix (2 more), 49 collected tests in the file.
- Suite labels and HTF context remain uncompared (they decide nothing; Gate9 binds each record to the result).

Details: `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md` §9.

**Status.** Implemented (source), tested (synthetic), independently reviewed (2026-12-08) with findings fixed; final review of F3/F6: ledger §13. **Not accepted; not deployed** (the running backend predates it; deployment is the user's restart, D3). Regression evidence: `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md` §3 and §13.4 (one clean full run per interpreter, reduced from three at the user's direction); status §12.

## 7. Limitations

- Synthetic data only. Nothing here measures trading effectiveness, frequencies or profitability. All Phase 3 test evidence is synthetic; none of it is empirical.
- BR, RR and LS parameters are `PROVISIONAL_UNVALIDATED` (K8), and the 0.25 ATR stop buffer is a provisional baseline (K4).
- Clearance is checked only at strategy time against the last close, and not re-checked by Phase 4 (§3.8, K7).
- `ERR_NO_BUFFER_SPACE` is not permanently resolved. The keep-alive harness avoided it in gate2, the gate3 run up to its stop, and gate4. That is evidence, not proof (§6.6, §6.9).
- Phase 4 constructs any strategy only when the coordinator authorises it. Shadow evaluation still covers trend continuation only.
- H4 is informational context only (`used_by_decisions: false`; no strategy declares an HTF requirement). M15 is supported and H4 Option B is not implemented. M5 and M1 remain unsupported.
- No cost evidence exists, so net reward-to-risk is not verified.
- The exact reason vocabulary is an explicit table in the coordinator, because the coordinator may import only the risk engine. A new reason code in a strategy or the interface must be added to it. Until then, the code is a defect and blocks preference (fail closed). The consistency tests in §6.11 fail if the table and the implementation diverge. The same applies to `REASON_CODES_REQUIRED` (Gate7): a change to a module's `REASON_CODES_REQUIRED` must be mirrored there, and `test_reason_codes_required_mirrors_the_interface_and_the_modules` fails until it is.
- ~~The coordinator and Phase 4's scan mirror the interface's reason-code rules only and do not re-run the full `validate_result`.~~ **Resolved by Gate8 (§3.6, §6.13):** Phase 4's scan now applies the full contract, and the coordinator does too when given the check. Remaining limits:
  - *Consistency, not authenticity.* The contract checks that a result agrees with itself, the registry and its candidate. A forger who also rebuilds the candidate and its content id consistently produces a result the contract accepts; no signature exists. Phase 4 still applies its own checks to such a result: same snapshot and candle, the NT-C guard, its own stop/target arithmetic, gross 1:2 and the net gate. The test `test_phase4_refuses_a_tc_suite_result_contradicting_the_t6_opportunity` shows such a contract-consistent result: the contract accepts it, and it is refused only because of the TC cross-check.
  - *TC level.* For trend continuation, the suite record's selected level is not cross-checked against T6's TC6 level. Phase 4 builds TC from the T6 opportunity and revalidates that level itself, and the test envelopes deliberately diverge the two.
  - *Direct callers.* The coordinator without a check (`market_analysis.py`, frozen) keeps the reason-code classification; its suites come from the interface, which has validated each result.
  - *End-to-end context (corrected at Gate9).* The genuine end-to-end tests use a supplied, labelled strategy context that shares only the symbol and candle time with its paired T6 analysis. It is not derived by `build_context` from the same bars: its price is about 1,300 pips away and its ATR differs. They establish strategy-to-Phase 4 integration, not same-market integration from market data to proposal (§6.13).
  - ~~*Analysis binding.* A result consistently re-labelled with another symbol, timeframe or context id passed the contract (Gate8 independent review, F1).~~ **Resolved by Gate9 (§3.6, §6.14):** Phase 4 binds every result to the analysis.
- **Gate9 remaining limits (market-analysis binding):**
  - *The suite's context id is the suite's own claim.* Phase 4 binds every result's `market_context_ref.context_id` to the suite's `context_id`. It does not recompute that id, which would require rebuilding the strategy context from T6 internals not carried in the envelope. The suite itself is bound to the analysis by snapshot id and candle (`as_of_utc`).
  - ~~*Analysis versus request.*~~ **Resolved by G9R-I1 (§6.15, 2026-12-08): Phase 4 now refuses an analysis whose symbol or timeframe differs from the request.** Original text: Phase 4 binds results to the analysis it received. It does not compare that analysis's own symbol or timeframe with the requested symbol and timeframe; the service requests the analysis for exactly those. Many existing tests deliberately pair an EURUSD envelope with a GBPUSD request, so adding that check was outside this correction's scope (not changed). This is a separate, deferred Phase 4 hardening item (independent review G9R-I1, register row 38), not part of the F1 correction.
  - *Exact timestamps.* `as_of_utc` must match the canonical serialisation exactly. Another serialisation of the same instant (`+00:00`) is refused, as every existing comparison already does.
  - *Unavailable contexts.* Results whose context was unavailable (R1/R2 windows) record no symbol, timeframe or time, so their binding cannot be verified and fails closed. Phase 4 refuses such analyses before the scan in any case (T6 decision, or the strategy's own not-evaluable status), so those refusals are unchanged (`test_control_an_unavailable_context_is_refused_before_the_scan_as_before`).
