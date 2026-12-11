# R-Phase 4 and R-Phase 5 — Implementation Report and Handover

**Date:** 4–5 December 2026 · **Status:** implemented, verified, independently reviewed and formally accepted; R-Phase 4 and R-Phase 5 accepted separately on 5 December 2026.
Formal acceptance of R-Phase 4 and of R-Phase 5 is the user's separate decision.

Specification: `docs/R_PHASE_4_5_SPECIFICATION_ADDENDUM.md` (the 39 criteria verbatim, the
architecture, the opportunity criteria, the decision model, calendar rules, journal v7 staging).
This report holds the evidence.

`COMPLETE — ALL R4/R5 CRITERIA, REQUIRED REGRESSION AND INDEPENDENT REVIEW PASSED — AWAITING USER ACCEPTANCE`

This means implementation and the specified verification are complete. It does **not** mean that R-Phase 4 or R-Phase 5 has been accepted: both remain awaiting your separate acceptance decisions.

*History:* this report was first issued as `INCOMPLETE — OUTSTANDING CRITERIA, FAILURES OR BLOCKERS REMAIN`. The only outstanding item was the repository-wide format check `ruff format --check .` (the CI command), which reported one file, `docs/phase2-multi-timeframe-interface-design.md` (Python code blocks inside a Markdown design document). That failure predated this work (its hash equalled the session-start baseline; last modified 3 Dec 2026) and was unrelated to R4/R5. With your approval it was then corrected by a formatting-only change, and the repository-wide format check now passes (§F).

---

## A. Executive outcome

- **Implemented:** R-Phase 4 (opportunity detection, classification, links, exposure-aware deterministic ranking) and R-Phase 5 (single lower-only resolver, four states, reasons and explanations, economic-calendar event risk, staged journal v7, API and a read-only combined-decision panel). The resume corrections are also in: M15-only cycle completeness, timeframe-eligibility integration across every view, research wording A and B, the cost-fixture fix, combined-decision browser verification with screenshots, and the Phase 3 documentation correction (DD-34) and DD-17 clarification.
- **Criteria:** 39/39 PASS (§B).
- **Regression:** final full runs on Python 3.13.3 and 3.11.8 both passed: 5,956 passed, 1 skipped, 0 failed, 0 errors, exit 0 (§F).
- **Independent review:** 1 HIGH, 3 MEDIUM and 3 LOW findings, all corrected with regression tests, followed by a final regression (§G).
- **Blockers:** none. **Incomplete:** nothing. The pre-existing Markdown format-check item described in the declaration's history note has been resolved (§F).
- **Not done by design:** no deployment, restart, production migration, broker interaction, execution or Git operation. Calendar runtime configuration is written but not active (restart not authorised).

## B. Criterion traceability (39 criteria)

Test files: `test_r45_opportunities.py` (OPP), `test_r45_event_risk.py` (CAL),
`test_r45_final_decision.py` (FD), `test_r45_cycle_completeness.py` (CC),
`test_r45_pipeline.py` (PIPE), `test_r45_journal_v7.py` (JV7), `test_r45_api.py` (API),
`test_r45_fixture_costs.py` (COST), `test_r45_review_corrections.py` (REV), `test_timeframe_eligibility.py` (TFE),
`test_browser_r45_decision.py` (BR), `test_browser_timeframe_eligibility.py` (BTFE).
"Passing evidence" = the final full regression runs in §F (both interpreters), in which every
listed test ran and passed.

### R-Phase 4 — Opportunity detection and ranking

| ID | Roadmap wording | Implementation | Tests | Status |
|---|---|---|---|---|
| R4-D1-AC1 | Criteria are measurable and deterministic | `opportunities.classify_opportunity`, `re_consistency`, `re_binding` (exactly one of five classifications, always with reasons) | OPP `test_only_a_consistent_bound_m15_approval_is_actionable`, `test_every_re_status_maps_to_exactly_one_classification` | PASS |
| R4-D1-AC2 | Per-strategy and combined criteria defined | Addendum §3.1/§3.2; `member_opportunities`, `build_opportunity_set`, `decision_completeness` | OPP `test_research_approval_is_approved_research_only`; CC all; TFE | PASS |
| R4-D1-AC3 | Criteria checked against Phase 3 outputs | `DecisionCycleService._member` (real envelope, coordinator v2 `coordinate`, `RiskService.assess(strategy_id=preferred)`) | PIPE `test_a_genuine_m15_buy_reaches_review_manual_end_to_end`, `test_production_costs_never_give_review_manual`; OPP forged/binding tests | PASS |
| R4-D2-AC1 | Same inputs always give the same ranking | `rank_key`, `rank` (pure, sorted groups) | OPP `test_ranking_is_identical_across_reruns_and_permutations`, `test_ranking_rule_covers_every_permutation_of_three_keys` | PASS |
| R4-D2-AC2 | Ties broken by a documented rule, not strategy priority | `RANKING_RULE`; equal keys share one rank (`tied: true`) | OPP `test_ranking_order_is_net_then_gross_then_cautions`, `test_a_remaining_tie_stays_a_tie_with_no_strategy_or_symbol_priority`, `test_rank_positions_skip_after_a_tie`; FD `test_mutant_tie_rule_removed` | PASS |
| R4-D2-AC3 | Tests pass | — | §F | PASS |
| R4-D3-AC1 | Duplicates from different strategies detected | `link_opportunities` (the coordinator's exact `_duplicate_key`) | OPP `test_duplicates_from_different_strategies_are_linked_and_kept` | PASS |
| R4-D3-AC2 | Overlaps kept and linked, not deleted | `link_opportunities` overlaps/conflicts; records untouched | OPP `test_cross_timeframe_same_direction_is_an_overlap_not_a_duplicate`, `test_linking_never_removes_or_alters_records`; PIPE `test_the_cross_timeframe_overlap_is_linked_and_kept` | PASS |
| R4-D3-AC3 | Tests pass | — | §F | PASS |
| R4-D4-AC1 | Existing exposure lowers priority of correlated opportunities | `assess_exposure`, `correlation` (tier 1), `rank_key` (tier first) | OPP `test_structural_correlation_lowers_the_tier_with_reasons`, `test_a_correlated_opportunity_ranks_below_an_uncorrelated_one`; PIPE `test_correlated_exposure_is_shown_and_lowers_the_tier` | PASS |
| R4-D4-AC2 | Reasoning shown in the output | `correlation().reasons`; panel "Exposure" column | OPP/PIPE as above; BR panel | PASS |
| R4-D4-AC3 | Tests pass | — | §F | PASS |
| R4-D5-AC1 | Ranking is identical across reruns | as R4-D2-AC1 + `cycle_id` | OPP rerun test; PIPE `test_reruns_are_identical`, `test_two_m15_pairs_rank_deterministically` | PASS |
| R4-D5-AC2 | Duplicate handling verified | as R4-D3 | OPP duplicate/linking tests | PASS |
| R4-D5-AC3 | All Phase 4 tests pass | — | §F | PASS |

### R-Phase 5 — Decision intelligence

| ID | Roadmap wording | Implementation | Tests | Status |
|---|---|---|---|---|
| R5-D1-AC1 | States defined, including WAIT, REJECT and NO_TRADE | `final_decision.STATES`, `SAFE_DEFAULT` | FD `test_the_four_states_and_the_safe_default` | PASS |
| R5-D1-AC2 | Transitions documented | Addendum §4.1; `TRANSITION_RULES`, `transition()`; journal `decision_transition` | FD `test_transitions_are_audit_records_never_inputs`, `test_wait_does_not_become_review_without_fresh_inputs`; JV7 | PASS |
| R5-D1-AC3 | Every decision carries a reason | `_reasons`; DB CHECK `json_array_length(reasons) >= 1` | FD `test_every_decision_carries_at_least_one_reason`; JV7 `test_check_constraints_refuse_an_actionable_research_record` | PASS |
| R5-D2-AC1 | Each decision names agreeing and conflicting strategies | `agreeing_strategies`, `conflicting_strategies` (M15), `research_*` (context) | FD `test_agreeing_and_conflicting_strategies_are_named`; CC `test_opposing_research_cannot_veto_m15` | PASS |
| R5-D2-AC2 | Explanation text traceable to evidence | `explain()` built only from structured reasons/outcomes | FD `test_the_explanation_is_built_only_from_the_structured_reasons`, `test_several_reject_subjects_are_listed_not_called_a_tie`, `test_missing_strategy_rows_are_not_described_as_no_qualified_strategy` | PASS |
| R5-D2-AC3 | Tests pass | — | §F | PASS |
| R5-D3-AC1 | Event windows applied per instrument | `event_risk.relevance` (either leg, `ALL`), `assess_opportunity` | CAL `test_relevance_uses_both_legs_and_all`, `test_window_boundaries` (10 cases), `test_an_event_for_another_currency_does_not_restrict`, `test_all_currencies_events_apply_to_every_pair` | PASS |
| R5-D3-AC2 | High-impact events trigger a veto or WAIT | `WINDOWS`; restriction → WAIT | CAL boundaries; PIPE `test_relevant_events_give_wait_with_the_reason` | PASS |
| R5-D3-AC3 | Calendar data source documented | `event_risk.SOURCE_DESCRIPTION`; Addendum §5; §E below | CAL `test_the_source_is_documented` | PASS |
| R5-D4-AC1 | Missing calendar data fails closed | `snapshot_view` (UNAVAILABLE/STALE/MALFORMED/COVERAGE) | CAL `test_a_missing_snapshot_is_never_no_events`, stale/naive/unreadable/coverage tests; PIPE `test_missing_or_stale_calendar_data_fails_closed` | PASS |
| R5-D4-AC2 | Vetoes logged with a reason | reasons in the decision; `LOGGER.info`; journal `calendar_restriction` (code, reason) | CAL window test; FD `test_calendar_restrictions_give_wait_with_the_reason`; JV7 `test_calendar_restrictions_are_journalled_with_reasons` | PASS |
| R5-D4-AC3 | Tests pass | — | §F | PASS |
| R5-D5-AC1 | Each state reachable and tested | `resolve` | FD `test_review_manual_is_reachable`, `test_no_trade_with_no_candidates`, calendar/exposure WAIT, `test_an_actionable_conflict_gives_reject`, `test_an_expired_proposal_gives_reject` | PASS |
| R5-D5-AC2 | NO_TRADE is the safe default | `resolve` exception fallback; combined-state rule | FD `test_malformed_inputs_fall_back_to_the_safe_default` | PASS |
| R5-D5-AC3 | Reasons recorded | decision `reasons`; journal `final_decision.reasons` | FD reason test; JV7 fresh-v7 test | PASS |
| R5-D6-AC1 | Pipeline tested from data to final decision | `DecisionCycleService.run` | PIPE (genuine envelopes, real RE, FakeMT5); API `test_post_runs_one_cycle_and_get_returns_it`; BR | PASS |
| R5-D6-AC2 | Edge cases covered | — | PIPE invalid requests, exposure failure, SELL, production costs; CC; CAL; FD malformed inputs and mutation checks | PASS |
| R5-D6-AC3 | All tests pass | — | §F | PASS |
| R5-D7-AC1 | All four strategy decisions shown beside the combined decision | `strategy_decisions(member)`; panel "Four strategy decisions per member" | PIPE `test_all_four_strategy_decisions_are_shown_beside_the_decision`; BR | PASS |
| R5-D7-AC2 | No result dropped by the combination step | every qualified record kept (CANDIDATE_ONLY / research classes) | PIPE same test; OPP `test_linking_never_removes_or_alters_records`; CC visibility tests | PASS |
| R5-D7-AC3 | Tests pass | — | §F | PASS |
| R5-D8-AC1 | Decision pipeline tests pass | — | §F | PASS |
| R5-D8-AC2 | Explanations reviewed on sample cases | sample explanations per state, §D.2; two wording defects found and corrected | FD explanation tests | PASS |
| R5-D8-AC3 | Strategy visibility confirmed | panel + API | BR `test_m15_cycle_shows_review_manual_with_research_context`; PIPE | PASS |

All 39 criteria: **PASS**. Every listed test ran and passed in both final full regressions (§F).

## C. Architecture and changed files

**Data flow:** explicit request (`POST /api/decision/cycle` or the dashboard button; no loop, no
scheduler) → `DecisionCycleService.run` (1–4 members, refused if invalid) → per member: the
unchanged `MarketAnalysisService` envelope, the unchanged coordinator v2 `coordinate(suite)`,
and `RiskService.assess(..., strategy_id=preferred)` for the preferred candidate only → one
exposure read per cycle → the cached calendar snapshot → `build_opportunity_set` (R4) →
`assess_calendar` (R5 input) → `resolve` (R5, lower-only) → optional journal v7 record → API
payload with all four strategy decisions per member and the combined decision.

**New files**

| File | Responsibility |
|---|---|
| `src/johanna/opportunities.py` | R4: request validation, `cycle_id`, classification (RE consistency and binding), duplicate/overlap/conflict links, exposure trust and structural correlation, deterministic ranking, `decision_completeness` (M15-only) |
| `src/johanna/event_risk.py` | R5 input: exact impact map, windows, currency relevance (incl. `ALL`), freshness, provider-week coverage |
| `src/johanna/final_decision.py` | R5: the single lower-only resolver (states, restrictions, review guard), reasons, explanations, research notes, transitions |
| `src/johanna/decision_cycle.py` | `CalendarDecisionSource` (existing adapter/cache), `DecisionCycleJournal` (v7, idempotent), `DecisionCycleService` |
| `src/johanna/web/modules/decision_cycle.js` | Read-only combined-decision panel (runs once per click) |
| `tests/r45_fixtures.py`, `tests/test_r45_*.py` (9 files), `tests/test_browser_r45_decision.py` | Tests (§B) |
| `docs/evidence/r-phase-4-5/` | Regression logs and JUnit XML, screenshots, sample explanations |
| `docs/R_PHASE_4_5_SPECIFICATION_ADDENDUM.md`, this report | Specification and evidence |
| `johanna.toml` | Calendar runtime configuration (not active; §E) |

**Modified files (by this work)**

| File | Change |
|---|---|
| `src/johanna/journal_store.py` | Additive: `SCHEMA_V7`, `MIGRATIONS_V7`, `V7_TABLES`. `MIGRATIONS` unchanged (v6) |
| `src/johanna/risk_service.py` | `assess(..., strategy_id=TREND_CONTINUATION)` keyword (backward compatible) |
| `src/johanna/application.py`, `src/johanna/api.py` | Wiring; `/api/decision/cycle` (GET/POST); `decision_cycle` web module registered |
| `web/modules/strategies.js` | Research wording helpers (`RESEARCH_RISK_APPROVED`, `coordinatorStateLabel`, `notDecisionEligibleText`, `researchWording`) on the existing backend-sourced policy |
| `web/modules/risk.js`, `overview.js`, `decisions.js` | Wording fixes A and B on Current Candidate, Overview, Decision Log and detail |
| `web/modules/state.js`, `analysis.js`, `app.js`, `styles.css` | Panel state, placement, handlers, styles |
| `tests/test_browser_risk.py`, `tests/test_browser_phase3_frontend.py` | Three assertions that required the old H1 wording updated to the required research wording (raw status asserted unchanged) |
| `docs/JOHANNA_CURRENT_STATUS.md`, `docs/JOHANNA_PHASE3_IMPLEMENTATION.md` | DD-34 Phase 3 acceptance note (historical text kept) |

**Frozen contracts unchanged** (SHA-256 against the session-start baseline): the 17 frozen
`analysis/*` modules, `live_market.py`, `market_analysis.py`, `strategy_coordination.py`
(coordinator v2), `risk_engine.py` (RE, `_coordination_blocks`, RiskPolicy), `cost_evidence.py`
(COST_TERMS semantics), `decision_journal.py`. Verified again after the final correction (all 23 identical).

## D. Decision and safety verification

### D.1 Safety properties

| Property | Evidence |
|---|---|
| RE remains authoritative | `classify_opportunity`: only a consistent, bound APPROVED on M15 is ACTIONABLE; `risk_engine.py` unchanged; PIPE `test_production_costs_never_give_review_manual` |
| Rejected/unverified cannot be promoted | OPP forged-status and binding tests; FD `test_mutant_unverified_promoted_to_actionable`; DB CHECK (JV7) |
| M15-only eligibility | `DECISION_TIMEFRAME`; TFE; CC research tests; review guard; DB CHECK |
| M15-only completeness | CC (11 tests, real pipeline); resolver re-derives from member rows; FD `test_mutant_incomplete_m15_cycle_reaches_review` |
| Exposure/calendar uncertainty fails closed | OPP exposure tests; CAL; FD WAIT tests and mutation checks (both layers) |
| WAIT cannot auto-promote | no prior state is an input; no loop; FD transition tests |
| Execution disabled | payload `execution: "DISABLED"`; no order path; `execution_enabled` refused by config |
| Scheduler off | not touched; no new background loop |
| No production journal migration | `MIGRATIONS[-1] == 6` (JV7 test); v7 only on temporary databases |
| No deployment or restart | running backend not touched (§E) |

### D.2 Sample explanations (R5-D8-AC2)

Generated from the final code (REJECT samples use hand-built resolver input, because a single valid service cycle cannot produce an expired proposal or two M15 records on one symbol). Saved in `docs/evidence/r-phase-4-5/sample_explanations.md`.

**REVIEW_MANUAL — M15 buy, opposing H1 research, failed D1 research** → `REVIEW_MANUAL`  
> Available for manual review (not an order). Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: RE_APPROVED_AND_UNRESTRICTED. Agreeing strategies: EURUSD trend_continuation@M15. Opposing research-only strategies (context, not a veto): EURUSD trend_continuation@H1. Research-only members incomplete (informational, not part of the decision): EURUSD D1. A human may review it; no order has been or will be placed.

**WAIT — high-impact USD event inside the window** → `WAIT`  
> Wait. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: CALENDAR_EVENT_WINDOW. Agreeing strategies: EURUSD trend_continuation@M15.

**WAIT — calendar unavailable** → `WAIT`  
> Wait. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: CALENDAR_UNAVAILABLE. Agreeing strategies: EURUSD trend_continuation@M15.

**REJECT — expired proposal (resolver input)** → `REJECT`  
> Rejected. Subject: trend_continuation on EURUSD M15 (bullish). Reason codes: PROPOSAL_EXPIRED. Agreement could not be established: no strategy decisions were recorded for the subject.

**REJECT — opposite actionable M15 opportunities (resolver input)** → `REJECT`  
> Rejected. Subjects: trend_continuation on EURUSD M15 (bullish); range_reversal on EURUSD M15 (bearish). Reason codes: UNRESOLVED_CONFLICT. Agreement could not be established: no strategy decisions were recorded for the subject.

**NO_TRADE — production costs (RE unverified)** → `NO_TRADE`  
> No trade. Reason codes: NOT_ACTIONABLE_UNVERIFIED_RESEARCH. Qualified strategies: EURUSD bullish: trend_continuation@M15.

**NO_TRADE — M15 failed, H1 RE-approved (research only)** → `NO_TRADE`  
> No trade. Reason codes: DECISION_MEMBER_INCOMPLETE, NOT_ACTIONABLE_APPROVED_RESEARCH_ONLY. Qualified strategies: EURUSD bullish: trend_continuation@H1.

This review found and corrected two wording defects in `explain()`: several REJECT subjects were labelled "Tied", and "No strategy qualified" was stated while a subject existed. Each has a test.

## E. Calendar status

- **Provider impact labels discovered** (live fetch 2026-12-04 19:40:54 UTC through the existing
  adapter/cache, 106 events, cached at `data/collectors/calendar/snapshots/week-2026-11-30.json`):
  `High` 10, `Medium` 15, `Low` 81.
- **Internal mapping (exact, case-sensitive):** `High`→high (30 min before/after), `Medium`→medium
  (15/15), `Low`→low (no restriction). Anything else → `unknown`, widest window, fail closed.
- **Currencies:** `EUR USD GBP JPY AUD CAD NZD CHF CNY` and `ALL` (provider `All`, upper-cased by
  the adapter; seen on OPEC meetings). Pairs map by their two ISO legs (`EURUSDc` → EUR, USD).
  `ALL` applies to every pair; any other label is unclassified and fails closed.
- **Boundary tests:** CAL `test_window_boundaries` (inclusive edges for High and Medium, Low none).
- **Freshness and coverage:** 6 h maximum age (exactly 6 h is fresh; future retrieval refused);
  every event inside the provider's Sunday–Saturday US-Eastern week; the required interval
  `[instant − 30 min, valid_until + 30 min]` inside it (CAL coverage tests, EST and EDT weeks).
- **Runtime configuration:** `johanna.toml` created, identical to the built-in defaults except
  `calendar_enabled = true` and `forex_factory_authorized = true` (validated by parsing it in
  isolation; no other difference).
- **Running-process activation:** **configured but not operationally active.** The running
  backend was started with built-in settings (no `--config`) and was not restarted (restart not
  authorised). It reads the cache only. Activation needs a start with `--config johanna.toml`.
- **Provider issues:** none open. Note: the running process ID in the resume prompt (2440) did
  not exist; the backend found running was a different process, left untouched.

## F. Regression evidence

| | Python 3.13.3 (`.venv`) | Python 3.11.8 (`.venv311`) |
|---|---|---|
| Command | `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs tests --junitxml=…` | `.venv311/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs tests --junitxml=…` |
| Start / finish (UTC) | 2026-12-04 21:40:11 / 21:57:57 | 2026-12-04 21:57:57 / 22:15:58 |
| Passed / failed / skipped / errors | 5,956 / 0 / 1 / 0 | 5,956 / 0 / 1 / 0 |
| Exit code | 0 | 0 |
| Duration | 1,063.9 s (17 min 44 s) | 1,079.6 s (18 min 0 s) |
| Evidence | `docs/evidence/r-phase-4-5/regression_313_final.{log,xml}` | `docs/evidence/r-phase-4-5/regression_311_final.{log,xml}` |

The skip is the existing `test_journal_store.py:107` POSIX `chmod` test, which cannot run on Windows.

**Every attempt in this cycle:**
- Intermediate 3.13.3 run before the review corrections: 5,939 passed, 1 skipped, exit 0, 1,109.0 s (`regression_313_run1.log`).
- The two final runs above.
- No `ERR_NO_BUFFER_SPACE` occurred in any of them. **Historical record:** the earlier timeframe-enhancement browser run was 191/192, with one Windows `net::ERR_NO_BUFFER_SPACE` failure. That run was not fully passing; it was environmental, and the affected tests passed in every run of this cycle.

**Static checks:**
- `ruff check .`: all checks passed.
- `ruff format --check src tests`: 278 files already formatted.
- `ruff format --check .` (at the time of the final regression): failed on one pre-existing Markdown file, `docs/phase2-multi-timeframe-interface-design.md` (historical result, kept for the audit trail).

**Format-check resolution (after the final regression, with your approval):**
- Command run: `ruff format docs/phase2-multi-timeframe-interface-design.md`. It was the only additional file changed to resolve the issue.
- It reformatted four Python code blocks in that document: `TimeframeRequirement`, `TimeframeView`, `MultiTimeframeContext` and the accessor list. The change was formatting only: comment alignment and the indentation of one continuation comment. With all whitespace removed the before and after texts are identical, and the line count is unchanged (1,348). No substantive design content changed.
- `ruff format --check .`: 365 files already formatted, exit code 0.
- `ruff check .`: all checks passed, exit code 0.
- The full regression suites were **not rerun** after this documentation-only correction. The results above stand as completed before it: Python 3.13.3 had 5,956 passed, 1 skipped, 0 failed; Python 3.11.8 had 5,956 passed, 1 skipped, 0 failed.
- `node --check`: app.js and all 28 modules OK.

**Browser:**
- Focused browser suites: 34 passed.
- `test_browser_r45_decision.py` captures console errors, uncaught exceptions and unhandled rejections in the tested pages, and none occurred.
- Screenshots: `docs/evidence/r-phase-4-5/r45_combined_decision_m15_review_manual.png`, `r45_combined_decision_research_only.png` and `r45_current_candidate_h1_research_approval.png`.
- In the full-page captures the fixed sidebar is drawn mid-page. That is a capture artefact, not a UI defect.

## G. Independent review

**Scope:** an independent read-only review agent (no file changes, no Git, no processes) covered the R4/R5 backend modules, the staged v7 schema, the API and wiring, the frontend modules, the tests and the specification, checked against the approved rules.

| # | Severity | Finding | Correction | Verification |
|---|---|---|---|---|
| H1 | HIGH | An idempotent replay returned the stored decision even when a fresh RE assessment on the same candle disagreed. Calendar, exposure and expiry were not re-checked. Confirmed by running code. | Every request is now evaluated in full. `cycle_id` = input id + an outcome fingerprint (`outcome_cycle_id`), so only an identical evaluation is a replay. | `test_r45_review_corrections`: changed RE, changed calendar, identical replay, stalled feed after expiry |
| M1 | MEDIUM | Journal-only idempotency could return a decision that was never recorded. | Covered by H1: a changed outcome is a new cycle, recorded with its transition. | `test_the_journal_records_a_changed_decision_as_its_own_cycle` |
| M2 | MEDIUM | M15 incompleteness was not stated in NO_TRADE reasons, and "no candidate qualified" was claimed when the M15 member had failed. | New codes `DECISION_MEMBER_INCOMPLETE` and `NO_DECISION_MEMBER`. `NO_QUALIFIED_CANDIDATE` is used only when every M15 member is complete. | 4 tests |
| M3 | MEDIUM | Raw `sqlite3.Error` escaped the journal handling (HTTP 500). | Caught and reported as `journal: {status: error}`. | `test_sqlite_errors_while_journalling_are_reported_not_raised` |
| L1 | LOW | The "cannot rank" fallback gave WAIT with no reason. | `RANKING_UNAVAILABLE` (temporary). | `test_a_missing_ranking_withholds_review_with_a_reason` |
| L2 | LOW | The panel hardcoded M15/H1/H4/D1 for requests. | Uses the backend policy. Without it the run button is disabled and no research timeframes are assumed. | browser `test_without_a_confirmed_policy_no_cycle_can_be_requested` |
| L3 | LOW | Exceptions outside `resolve()` gave HTTP 500. | Safe NO_TRADE with `CYCLE_EVALUATION_FAILED`; malformed RE reason items and non-datetime event times are handled. | 3 tests |

The review found no defects in classification, ranking, links, exposure, calendar rules, member validation, journal v7 constraints, frontend wording or scope limits.

**Additional corrections from this cycle's own checks:**
- Explanation wording: "Tied" was used for REJECT subjects, and "No strategy qualified" was stated beside a subject.
- A research member's strategy row in the panel showed "preferred for RE".

**After correction:** all 14 new correction tests, all R4/R5 suites and both full regressions passed. No actionable findings remain open.

## H. Separate phase outcomes

**R-Phase 4 — Opportunity detection and ranking**
- **Criteria:** 15/15 PASS (R4-D1…R4-D5).
- **Implementation:** complete (`opportunities.py`; decision-cycle wiring; panel).
- **Regression:** passed on both interpreters (§F).
- **Independent review:** H1/M1 (cycle identity) and L3 (robustness) corrected and verified.
- **Limitations:**
  - Correlation is structural only (same symbol or shared currency leg), not statistical.
  - The saved preferences `currency_exposure_limit_pct`, `correlation_limit` and `max_open_positions` are reported as "saved, not enforced" (Phase 7).
  - Only the coordinator-preferred candidate per member receives an RE assessment (Phase 3 K1). The others stay candidate-only.
- **Evidence for acceptance:** §B, §F and §G; `test_r45_opportunities.py`, `test_r45_pipeline.py`.

**R-Phase 5 — Decision intelligence**
- **Criteria:** 24/24 PASS (R5-D1…R5-D8).
- **Implementation:** complete (`final_decision.py`, `event_risk.py`, `decision_cycle.py`, staged journal v7, API, combined-decision panel).
- **Regression:** passed on both interpreters (§F).
- **Independent review:** M2, M3, L1 and L2 corrected and verified, plus the explanation wording fixes.
- **Limitations:**
  - Calendar runtime configuration is not active until a start with `--config johanna.toml`; the running backend reads the cache only.
  - Journal v7 is staged: the production journal stays at v6 and returns `not_installed`. Registering v7 needs separate approval.
  - Production `COST_TERMS` is empty, so live M15 proposals stay UNVERIFIED and resolve to NO_TRADE. REVIEW_MANUAL is reachable today only with synthetic test costs.
- **Evidence for acceptance:** §B, §D.2, §E, §F and §G; screenshots.

The two phases have separate acceptance gates; neither is accepted here.

## I. Completion declaration

`COMPLETE — ALL R4/R5 CRITERIA, REQUIRED REGRESSION AND INDEPENDENT REVIEW PASSED — AWAITING USER ACCEPTANCE`

This means implementation and the specified verification are complete. It does **not** mean that R-Phase 4 or R-Phase 5 has been accepted: both remain awaiting your separate acceptance decisions.

*History:* this report was first issued as `INCOMPLETE — OUTSTANDING CRITERIA, FAILURES OR BLOCKERS REMAIN`. The only outstanding item was the repository-wide format check `ruff format --check .` (the CI command), which reported one file, `docs/phase2-multi-timeframe-interface-design.md` (Python code blocks inside a Markdown design document). That failure predated this work (its hash equalled the session-start baseline; last modified 3 Dec 2026) and was unrelated to R4/R5. With your approval it was then corrected by a formatting-only change, and the repository-wide format check now passes (§F).

## J. Formal acceptance

Formal acceptance of R-Phase 4 and of R-Phase 5 is the user's decision, taken separately.

| Phase | Decision | Date |
|---|---|---|
| **R-Phase 4 — Opportunity Detection and Ranking** | **ACCEPTED** | 5 December 2026 |
| **R-Phase 5 — Decision Intelligence** | **ACCEPTED** | 5 December 2026 |

**Decision authority:** the user's explicit acceptance in the ChatGPT project conversation.

The two decisions were given separately and in this order:
1. The user explicitly accepted R-Phase 4.
2. The user then, separately, explicitly accepted R-Phase 5.

Both are explicit user decisions. Neither was inferred from implementation completion, the
completion declaration (§I), test results or the independent review.

**What acceptance does not change.** Acceptance records the user's decision on the delivered
work and evidence above; it authorises nothing operational. In particular:
- The application has not been deployed, and the backend has not been restarted.
- The calendar configuration written to `johanna.toml` is not active in the running backend.
- The production journal has not been migrated: it stays at schema v6, and v7 remains staged.
- Execution remains **DISABLED** and the shadow scheduler remains **OFF**.
- No broker or MT5 connection was used, and live trading is not authorised.
- Production `COST_TERMS` remain empty, so proposals that require costs remain **UNVERIFIED**.

No subsequent implementation phase (R-Phase 6 or later) has been started.
