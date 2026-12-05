# Phase 7 acceptance matrix: cost and risk intelligence

**Date:** 5 December 2026.

**Method:** each criterion records:
- its requirement;
- where it is implemented;
- how it is verified;
- the test evidence;
- a result of PASS, FAIL or BLOCKED.

The test files are under `tests/`. All tests use synthetic fixtures:
- FakeMT5;
- synthetic cost terms labelled as test data;
- temporary storage and throw-away v7 journals.

No broker, credentials or network are used.

**Result summary:**
- 89 criteria: 88 PASS, 0 FAIL, 1 BLOCKED. Updated for D15/D16 on 5 December 2026:
  - CE-7 (D16) moved to PASS (integration verified; D16 acceptance itself is your decision);
  - CE-6 (D15 real evidence) stays BLOCKED, on user-supplied evidence and approvals;
  - R7-2 passes for its schema and tooling part only;
- RG-1 and RG-2 PASS: 6,053 passed, 1 skipped, 0 failed on both Python 3.13.3 and 3.11.8.

## Roadmap Phase 7 tasks (R7)

| ID | Roadmap task | Outcome | Result |
|---|---|---|---|
| R7-1 | Cost systems review (D16) | Reviewed and reconciled: one pathway `costs.admission` → registry → `ProductionCostGate` → Risk Engine (D16 table below) | PASS |
| R7-2 | Cost evidence schema (D15) | Existing schemas reused (`costs.models`, `cost_evidence`); collector corrected to Standard Cent / USC; real platform evidence collected 5 December 2026; commission and slippage unverified (D15 table below) | PASS (schema and collection tooling); real-evidence completion BLOCKED (CE-6) |
| R7-3 | Correlation safeguards design | Methodology §4.5 | PASS |
| R7-4 | Correlation safeguards build | `correlation.py`; the RE `exposure` area | PASS |
| R7-5 | Cost and risk tests | `test_p7_*.py`, `test_browser_p7.py` | PASS |
| R7-6 | Simultaneous allocation review | `risk_allocation.py`, methodology §5 | PASS |
| R7-7 | Cost/risk integration review | Integrated into the RE path. Production cost-gate integration done (D16, CE-7); **no real terms approved** | PASS |
| R7-8 | Phase 7 acceptance | This matrix. D15 and D16 are recorded as outstanding; none is assumed | PASS |

## Cost evidence (CE)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| CE-1 | Every component keeps its provenance (source, dates, status, fingerprint) | `risk_engine._cost_components` (`evidence.record`) | API field inspection; UI provenance rows | `test_p7_api_persistence::test_proposal_api_exposes_cost_and_risk_intelligence`; `test_browser_p7::test_exposure_and_cost_intelligence_render_from_the_backend` | PASS |
| CE-2 | Missing, expired or out-of-scope evidence is never zero | `cost_evidence.assess_component` (unchanged), `_cost_components` | Production-default run | `test_p7_risk_intelligence::test_production_costs_give_structured_reason_codes`; existing `test_risk_safeguards::test_missing_slippage_is_never_zero` | PASS |
| CE-3 | Structured reason codes per component | `_cost_components`, `_swap_cost` | Code assertions | `test_production_costs_give_structured_reason_codes` | PASS |
| CE-4 | Swap causes distinguish broker data (U2) from cost evidence (U3) | `_swap_cost.unverified(reason, code, cause)` | Two scenarios | `test_swap_causes_are_distinguished` | PASS |
| CE-5 | M15 swap can be established once an M15 holding value is approved; none invented | `cost_evidence.TIMEFRAMES`; `HOLDING_PROPOSALS` unchanged | With and without a synthetic M15 value | `test_an_m15_negative_swap_can_be_established_with_an_approved_m15_holding`; `test_r45_fixture_costs::test_m15_is_a_supported_holding_timeframe_without_a_proposed_value` | PASS |
| CE-6 | Real cost evidence collected | `scripts/collect_mt5_cost_evidence.py` (corrected to Standard Cent / USC); `artifacts/mt5-cost-evidence/mt5-cost-evidence-20261205T111520Z.{json,csv}` | Read-only capture: USC and cent unit confirmed, specifications for EURUSDc, GBPUSDc and USDJPYc validated by the production parser; account type indicated, not conclusive; commission and slippage unverified; spreads stale (market closed) | `tests/test_mt5_cost_collector.py` (25); collector document §4 | **BLOCKED** (account-type confirmation, Standard Cent commission statement, slippage, M15 holding; see D15 table) |
| CE-7 | Production cost-gate integration of `costs/` | `cost_gate.ProductionCostGate` (application → `RiskService`); `costs/admission.py`; `cost_policy.approved_records` | Full registry pathway in temporary journals; four strategies × twelve cases; fail-closed gate modes; isolation test still passes | `tests/test_d15_d16_cost_gate.py` (83); `tests/test_costs_integration.py`; `test_browser_p7` D16 tests (2) | **PASS** (integrated and tested; no production approvals exist) |

## Cost calculation (CC)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| CC-1 | Spread counted once (in the prices) | `_cost_components` (unchanged) | Existing safeguard | `test_risk_safeguards::test_spread_is_counted_exactly_once` | PASS |
| CC-2 | Commission, swap and slippage added to the loss and deducted from the reward | `_net_gate`, `_size` | Existing safeguard | `test_no_cost_is_counted_twice` | PASS |
| CC-3 | Net reward:risk ≥ 1:2 with all costs established | `_net_gate` | Existing tests | `test_risk_safeguards::test_a_supplied_slippage_bound_can_reach_the_approval_branch` | PASS |
| CC-4 | Partial costs: a certain breach is rejected (lower bound) | `_net_gate` (`net_reward_risk_bound`) | Synthetic commission 400 with slippage missing | `test_established_costs_alone_can_reject_the_net_ratio` | PASS |
| CC-5 | Cost impact (share of risk, reward reduction, net ratio) | `_net_gate` (`cost_impact`) | Numeric assertions | `test_cost_impact_reports_share_and_net_ratio` | PASS |
| CC-6 | Zero-cost operation supported explicitly | `_net_gate`, `_cost_components` | Zero terms | `test_zero_cost_operation_is_supported_and_explicit` | PASS |
| CC-7 | `cost_impact.reason_codes` and per-component status, value, code and cause | `_net_gate` | API | `test_proposal_api_with_production_costs_lists_blocked_checks` | PASS |

## Risk limits, sizing and volume (RS) and daily risk (DR)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| RS-1 | 0.5% per trade on equity, cost-inclusive | `_size` | Existing suite | `test_risk_safeguards::test_commission_reduces_the_volume`, `test_negative_swap_reduces_the_volume`, `test_commission_and_swap_are_included_together` | PASS |
| RS-2 | Volume rounded down, never raised to the minimum | `floor_volume`, `_size` | Existing suite | `test_risk_engine::test_volume_is_rounded_down_for_different_budgets`, `test_below_minimum_volume_is_rejected_not_rounded_up` | PASS |
| RS-3 | Budget = min(per-trade, daily, currency headroom, correlated headroom), with the binding basis named | `_size` | Basis assertions | `test_currency_headroom_caps_the_sizing_budget`; `test_boundary_headroom_equal_to_the_per_trade_limit_keeps_the_per_trade_basis` | PASS |
| RS-4 | A headroom below the broker minimum is rejected with the limit's category | `_size` | Category assertion | `test_a_headroom_below_the_minimum_volume_names_the_exposure_category` | PASS |
| DR-1 | 2% of min(balance, equity) with realised, open and pending risk | `_daily` (unchanged) | Existing suite | `test_risk_engine::test_open_position_and_pending_order_risk_are_counted` | PASS |
| DR-2 | Daily final check on the final loss | `_final_budget` | Existing suite | `test_risk_safeguards::test_remaining_daily_allowance_binds_when_lower` | PASS |
| DR-3 | Combined daily risk across simultaneous proposals | `risk_allocation._combined` | Allocation | `test_p7_allocation::test_daily_limit_is_checked_on_the_combined_risk` | PASS |

## Margin (MG)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| MG-1 | Free margin and margin level checked, distinguishing calculator failure, reconciliation failure and limit breach (categories) | `_margin`, `_CHECK_CATEGORY` | Categories | `test_s12_free_margin_failure_is_not_hidden_behind_missing_costs`; `test_profit_calculator_disagreement_is_an_independent_unverified` | PASS |
| MG-2 | Combined margin across simultaneous proposals | `risk_allocation._combined` | Allocation | `test_combined_margin_breach_is_rejected` | PASS |

## Structural currency exposure (CX)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| CX-1 | Open positions + orders + proposal ≤ 4 | `_position_count` | 4 and 3 existing | `test_open_position_count_limit_rejects`; `test_three_open_positions_still_fit` | PASS |
| CX-2 | Directional currency risk ≤ 1.5% caps sizing | `_exposure`, `_size` | Headroom 4.5 | `test_currency_headroom_caps_the_sizing_budget` | PASS |
| CX-3 | An exhausted currency limit is rejected (`EXPOSURE`) | `_exposure` | Risk 15 of 15 | `test_exhausted_currency_limit_is_a_rejection` | PASS |
| CX-4 | Opposite directions are not counted or netted; unclassifiable items count against both legs | `_exposure` | Opposite side | `test_opposite_currency_directions_do_not_count` | PASS |

## Correlation (CR)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| CR-1 | Correlated same-side exposure uses the group limit (`CORRELATION`) | `_exposure` | GBPUSD with ρ ≈ 1 | `test_a_correlated_same_side_position_uses_the_group_limit` | PASS |
| CR-2 | Opposite sides of correlated instruments offset | `_effective_correlation` | GBPUSD sell | `test_opposite_sides_of_correlated_instruments_offset` | PASS |
| CR-3 | Missing evidence gives UNVERIFIED, never zero | `_exposure` | Short history | `test_missing_correlation_evidence_is_unverified_never_zero` | PASS |
| CR-4 | A certain breach is not hidden by unknown correlation | `_exposure` | Identity 15 plus unknown | `test_a_certain_breach_is_not_hidden_by_unknown_correlation` | PASS |
| CR-5 | Estimator: no look-ahead, common timestamps, sufficiency, CI, degenerate and malformed input | `correlation.py` | 16 unit tests | `test_p7_correlation.py` | PASS |

## Simultaneous allocation (SA)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| SA-1 | Proposals that fit together are all allocated | `allocate` | Two proposals | `test_proposals_that_fit_together_are_all_allocated` | PASS |
| SA-2 | The lower-ranked breaching proposal is rejected (`ALLOCATION`) | `allocate`, `apply_allocation` | Four USD-short proposals | `test_the_lower_ranked_proposal_breaching_the_currency_limit_is_rejected` | PASS |
| SA-3 | Daily, margin and position-count limits are combined | `_combined` | Three scenarios | `test_daily_limit_*`, `test_combined_margin_*`, `test_open_position_limit_counts_existing_exposure` | PASS |
| SA-4 | A tied group is decided all-or-none | `allocate` | Equal keys | `test_a_tied_group_is_decided_all_or_none` | PASS |
| SA-5 | Deterministic, idempotent, permutation-invariant; inputs unchanged | `allocate` | 24 permutations | `test_allocation_is_permutation_invariant_and_idempotent` | PASS |
| SA-6 | Fail-closed inputs: unknown correlation, server mismatch, untrusted exposure (WAIT preserved), research never allocated | `allocate` | Six tests | `test_unknown_correlation_*`, `test_server_mismatch_*`, `test_untrusted_exposure_*`, `test_research_timeframes_*`, `test_the_cycle_keeps_wait_when_exposure_is_untrusted`, `test_malformed_estimates_are_unknown` | PASS |

## Risk Engine integration (RE)

| ID | Requirement | Location | Verification | Evidence | Result |
|---|---|---|---|---|---|
| RE-1 | v8 with the mandatory `exposure` area; three statuses unchanged | `risk_engine` | Structure | `test_version_area_and_categories_are_published` | PASS |
| RE-2 | Every check, rejection and unverified item has a category | `_Result.check` | All checks | `test_version_area_and_categories_are_published` | PASS |
| RE-3 | No masking: S12 is REJECTED with costs missing | `plan_trade` bounds mode, `_finalise_bounds` | S12 | `test_s12_free_margin_failure_is_not_hidden_behind_missing_costs` | PASS |
| RE-4 | Dependent checks are listed as `BLOCKED_BY_COSTS` | `_Result.check(blocked_by=)` | Blocked list | `test_margin_depending_on_the_cost_inclusive_volume_is_blocked_by_costs`; changed `test_unestablished_costs_prevent_verified_sizing` | PASS |
| RE-5 | Allocation is lower-only | `apply_allocation` | Unit | `test_apply_allocation_is_lower_only_and_does_not_mutate` | PASS |

## Four strategies (ST)

These tests are parametrised over `trend_continuation`, `breakout_retest`, `range_reversal` and `liquidity_sweep_reversal`.

| ID | Requirement | Evidence | Result |
|---|---|---|---|
| ST-1 | Valid proposal passes every area including exposure | `test_each_strategy_valid_proposal_passes_every_area[*]` | PASS |
| ST-2 | Missing costs keep the independent checks (broker, margin at bounds) and list the blocked ones | `test_each_strategy_missing_costs_keeps_independent_checks[*]` | PASS |
| ST-3 | Conflicting exposure is rejected | `test_each_strategy_conflicting_exposure_is_rejected[*]` | PASS |
| ST-4 | Boundary (headroom equals the per-trade limit) is approved; invalid or missing account input is UNVERIFIED | `test_each_strategy_boundary_and_stale_inputs[*]` | PASS |

## API (AP) and persistence (PS)

| ID | Requirement | Evidence | Result |
|---|---|---|---|
| AP-1 | `/api/risk/proposal` exposes exposure, cost impact, categories, blocked checks and allocation; no identifiers leak | `test_p7_api_persistence::test_proposal_api_exposes_cost_and_risk_intelligence` | PASS |
| AP-2 | Production costs list blocked checks and reason codes | `test_proposal_api_with_production_costs_lists_blocked_checks` | PASS |
| AP-3 | `/api/costs/readiness` covers M15 | `test_cost_readiness_api_covers_m15` | PASS |
| AP-4 | `/api/configuration` reports the enforced limits | `test_configuration_reports_the_enforced_exposure_limits`; `test_trading_config` (changed assertion) | PASS |
| AP-5 | The cycle payload carries allocation and the extended RE view | `test_decision_cycle_api_payload_carries_allocation` | PASS |
| PS-1 | Allocation and categories persisted in the **temporary** v7 journal | `test_v7_journal_persists_allocation_and_categories` | PASS |
| PS-2 | An identical replay records nothing new (idempotent); audit chain valid | same test | PASS |
| PS-3 | Production `MIGRATIONS` unchanged at v6; no production database touched | `test_production_migrations_are_unchanged`; `test_r45_journal_v7::test_production_migrations_stay_at_v6` | PASS |

## Frontend (FE)

| ID | Requirement | Evidence | Result |
|---|---|---|---|
| FE-1 | Exposure, correlation members and cost intelligence render from backend fields | `test_browser_p7::test_exposure_and_cost_intelligence_render_from_the_backend` | PASS |
| FE-2 | Categories, blocked checks, lower bounds and bounds-mode margin; no misleading green | `test_missing_costs_show_categories_blocked_checks_and_bounds` | PASS |
| FE-3 | A margin rejection is visible with costs missing | `test_a_margin_rejection_is_not_hidden_by_missing_costs` | PASS |
| FE-4 | Cost readiness (M15) with loading, error and stale states | `test_cost_readiness_panel_covers_m15_and_its_error_state` | PASS |
| FE-5 | Cycle: allocation, enforced limits, extra M15 pairs, DECISION ELIGIBLE chip | `test_the_cycle_shows_allocation_and_enforced_limits` | PASS |
| FE-6 | No new control on the risk page; no execution wording | existing `test_browser_risk::test_no_action_controls_and_no_execution_wording` (unchanged) | PASS |
| FE-7 | No frontend recalculation | Code review: `cost_risk.js` only formats backend values (utilisation % is display formatting of used/limit) | PASS |

## Fail-closed (FC)

| ID | Requirement | Evidence | Result |
|---|---|---|---|
| FC-1 | Unavailable exposure is UNVERIFIED in the exposure area | `test_unavailable_exposure_is_unverified_in_the_exposure_area` | PASS |
| FC-2 | No exposure means no correlation reads | `test_no_exposure_means_no_correlation_reads` | PASS |
| FC-3 | Malformed correlation estimates are unknown | `test_malformed_estimates_are_unknown[*]`; `_effective_correlation` (malformed means correlated) | PASS |
| FC-4 | The RE stays pure (no I/O, clock or providers) | `test_risk_engine::test_risk_modules_have_no_io_clock_or_providers` | PASS |

## Regression, security and architecture (RG)

| ID | Requirement | Evidence | Result |
|---|---|---|---|
| RG-1 | Full suite on Python 3.13.3 | Implementation report §5: 6,053 passed, 1 skipped (POSIX chmod), 0 failed | PASS |
| RG-2 | Full suite on Python 3.11.8 | Implementation report §5: 6,053 passed, 1 skipped (POSIX chmod), 0 failed | PASS |
| RG-3 | `ruff check` and `ruff format --check` | Implementation report §5 | PASS |
| RG-4 | `node --check` on every frontend module | Implementation report §5 | PASS |
| RG-5 | Execution disabled; no order path added | Grep: no `order_send` or `order_check`; `READ_ONLY_CALLS` assertions in the existing suites | PASS |
| RG-6 | No secrets, credentials, account identifiers or provider calls | AP-1; no network code added | PASS |
| RG-7 | No production journal or database migration | PS-3 | PASS |
| RG-8 | Changed existing assertions justified, none deleted or skipped | Implementation report §4 | PASS |

## Documentation (DC)

| ID | Deliverable | Location | Result |
|---|---|---|---|
| DC-1 | Implementation report | `PHASE_7_IMPLEMENTATION_REPORT.md` | PASS |
| DC-2 | Acceptance matrix | this document | PASS |
| DC-3 | Architecture | `PHASE_7_COST_AND_RISK_INTELLIGENCE.md` §1 | PASS |
| DC-4 | Cost documentation | same, §2–3 | PASS |
| DC-5 | Risk and allocation methodology | same, §4–5 | PASS |
| DC-6 | API and frontend | same, §6–7 | PASS |
| DC-7 | Test report, review findings and limitations | implementation report §4–6; methodology §8 | PASS |

## D16: production cost-gate reconciliation (5 December 2026)

Targeted tests only; the full regression suite was not run, as instructed.

| ID | Requirement | Implemented | Tested | Verified with real evidence | Depends on user approval | Blocked externally |
|---|---|---|---|---|---|---|
| D16-1 | Inspect `costs/` and the production gate; identify the Risk Engine contract (`CostTerms` / `CostComponent` / `HoldingAssumption`) | Yes (collector doc §6; methodology §9) | n/a | n/a | No | No |
| D16-2 | Integrate through the existing architecture; no competing source of truth | Yes: registry → `ProductionCostGate` → `RiskService`; `COST_TERMS` stays empty; no parallel gate | Yes (`test_case_12_*`, `test_the_application_risk_service_reads_the_gate_*`) | No production records yet | Yes: every record needs your approval | No |
| D16-3 | Instrument- and broker-specific applicability | Yes: admission refuses non-Exness, non-Standard-Cent, non-USC and wrong symbols; engine checks scope and the per-instrument fingerprint | Yes (refusal matrix; `test_case_04_*`) | Fingerprints computed from the real capture | No | No |
| D16-4 | Provenance, verification time, freshness, expiry | Yes: source and dates carried through; 30-day approval expiry; `costs.terms.source` in every result | Yes (`test_case_03_*`, expired-approval test) | No | Yes | No |
| D16-5 | Unsupported, stale, malformed or incomplete evidence stays unverified | Yes | Yes (admission refusals; gate modes; cases 2–7) | n/a | No | No |
| D16-6 | No double counting | Yes: spread, swap, specs and conversions refused at admission; spread inside prices once | Yes (`test_spread_swap_and_specification_records_never_enter_*`) | n/a | No | No |
| D16-7 | Consistent units and account-currency conversion | Yes: lot size must equal the contract size; USD→USC ×100 recorded; slippage price→points via the verified point | Yes (`test_case_05_*`; slippage-points test; collector USC tests) | USC unit confirmed by real tick values | No | No |
| D16-8 | Risk Engine authority and reason codes preserved | Yes (engine logic unchanged; version 8) | Yes (all Phase 7 suites pass) | n/a | No | No |
| D16-9 | Margin and risk failures visible without costs | Yes (unchanged) | Yes (`test_case_08_*`, `test_case_09_*`, `test_case_10_*`) | n/a | No | No |
| D16-10 | No downstream component turns UNVERIFIED into approval | Yes (allocation lower-only; gate excludes synthetic by default) | Yes (`test_case_11_*`; `test_the_default_production_gate_never_approves_synthetic_*`) | n/a | No | No |
| D16-11 | Frontend shows source, applicability, status, timestamps, components, reasons; computes nothing | Yes (`cost_risk.js`) | Yes (2 browser tests; 41 browser tests across the cost panels) | n/a | No | No |
| D16-12 | Persistence safety | Yes: no schema change; registry tests use temporary journals; production journal stays v6 | Yes | n/a | M15 storage needs a migration (D15-9) | No |
| D16-13 | Conflicting holding approvals fail closed (review R1) | Yes: both excluded and named; `proposed_terms()` refuses to pick one | Yes (`test_review_two_approved_holding_periods_*`) | n/a | No | No |
| D16-14 | Frontend shows the commission lot size and excluded records (review R2) | Yes | Yes (`test_review_the_gate_view_carries_*`; `test_d16_excluded_records_are_listed_*`) | n/a | No | No |
| D16-15 | USC evidence cannot apply to a USD account; conversions explicit | Yes (unchanged engine checks) | Yes (`test_review_usc_evidence_cannot_apply_to_a_usd_account_*`) | n/a | No | No |

**D16 status (reconciled):**
- authorised (5 December): yes;
- implemented: yes;
- tested (targeted): yes;
- independent review: PASS, after fixes R1 and R2;
- **acceptance: pending your decision; recommended**, independently of D15;
- production approval of real evidence: none.

Live approval readiness is **not** claimed.

## D15: real broker cost evidence (5 December 2026)

| ID | Evidence | Implemented | Tested | Verified with real evidence | Depends on user approval | Blocked externally |
|---|---|---|---|---|---|---|
| D15-1 | Broker and account currency (Exness, USC) | Yes (collector) | Yes | **Yes** (MT5, 5 December 2026) | No | No |
| D15-2 | Account type Standard Cent | Indicators recorded | Yes | **Indicated, not conclusive** | Yes: your Personal Area account type or Exness confirmation | MT5 has no account-type field |
| D15-3 | Contract size, tick size and value, point, pip, volume limits, margin and profit currency | Yes | Yes | **Yes** (EURUSDc, GBPUSDc, USDJPYc validated; 26 forex symbols captured) | No | No |
| D15-4 | Swap mode, rates, triple day | Yes | Yes | **Yes** (live MT5; the engine reads live) | No | No |
| D15-5 | Spread | Yes | Yes | Observed, **stale** (Friday close); not representative | No | Market closed at capture; a market-hours sample is needed |
| D15-6 | Illustrative margin and account leverage | Yes | Yes | **Yes** (USC, hand-checked; 1:2000) | No | No |
| D15-7 | Commission (Standard Cent) | Admission path ready | Yes (admission tests) | **No** | Yes: approval once evidence exists | Official page refuses automated retrieval (HTTP 403); you need to supply the verbatim statement |
| D15-8 | Slippage | Admission path ready (labelled modelling assumption) | Yes | **No** | Yes: an approved assumption or authorised fills | No trades, no history (by restriction) |
| D15-9 | M15 holding value | Parameter, unit, effect and dependency documented. **No implementation-backed range:** no strategy defines a holding horizon, and the baseline protocol holds until stop or target. | Yes (CE-5; `test_review_an_m15_holding_cannot_be_stored_in_the_v6_registry`) | n/a | Yes: the value (or a derivation method, e.g. replay under D11/D12), plus registry migration authorisation | No |
| D15-10 | Manual approval of each real record | Registry decision path exists | Yes | No records yet | Yes | **No operator workflow** to record and approve (gap R4) |

**D15 status (reconciled):**
- authorised (5 December, read-only): yes;
- implemented: partly (collector corrected; one capture);
- tested: yes;
- **acceptance: no**, because the real-evidence requirements D15-2, D15-5, D15-7, D15-8, D15-9 and D15-10 are unmet;
- production approval: none.

D15 stays **PENDING**.
