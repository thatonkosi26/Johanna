# Phase 7 implementation report: cost and risk intelligence

**Date:** 5 December 2026.

**Branch:** `phase-2.1-live-market-analysis`, working tree; no Git command was run.

**Authority:** the Phase 7 programme brief of 5 December 2026. It authorised the full implementation without per-step approvals, within the stated security and scope constraints.

**Companion documents:**
- methodology, architecture, API, frontend and limitations: [PHASE_7_COST_AND_RISK_INTELLIGENCE.md](PHASE_7_COST_AND_RISK_INTELLIGENCE.md);
- criteria: [PHASE_7_ACCEPTANCE_MATRIX.md](PHASE_7_ACCEPTANCE_MATRIX.md).

## 1. Summary

Phase 7 makes the Risk Engine's cost and risk reasoning explicit, and closes three gaps.

1. **Masking defect (§21, scenario S12) fixed.**
   - **Before:** with transaction costs missing, the engine skipped the MT5 calculators, margin, free margin and margin level. A margin failure was hidden behind a cost-only UNVERIFIED.
   - **Now:** the broker checks always run, and the calculators run at the volume bounds.
   - **Result:** a failure that holds at every volume is REJECTED. A check that needs the cost-inclusive volume is reported as **blocked by costs**.
2. **Exposure limits now enforced.** They were previously "saved, not enforced (roadmap Phase 7)". A new mandatory `exposure` area enforces:
   - at most 4 open positions, pending orders and the proposal;
   - 1.5% directional currency risk;
   - 1.5% statistically correlated risk (H1 Pearson, conservative 95% bound ≥ 0.70).
   These limits cap the sizing budget. Unknown correlation is never treated as zero.
3. **Simultaneous allocation.** Approved M15 proposals in one decision cycle are now checked **together**:
   - the rule is deterministic, permutation-invariant and idempotent;
   - tied groups are decided all-or-none;
   - verdicts are lower-only.

Each result now also carries:
- a **category** on every check and reason;
- per-component **cost reason codes and causes**;
- a **partial-cost lower bound** that rejects certain net-ratio breaches;
- a **cost impact** view.

M15 is now a supported holding timeframe; no M15 value is invented. The dashboard presents all of this without recalculation.

**What did not change:**
- execution is DISABLED;
- `COST_TERMS` is empty;
- the production journal stays at v6;
- D15 and D16 remain **PENDING**: none was assumed.

## 2. Files

**New:**
- `src/johanna/correlation.py`
- `src/johanna/risk_allocation.py`
- `src/johanna/web/modules/cost_risk.js`
- `tests/test_p7_risk_intelligence.py` (46 tests)
- `tests/test_p7_allocation.py` (22)
- `tests/test_p7_correlation.py` (16)
- `tests/test_p7_api_persistence.py` (7)
- `tests/test_browser_p7.py` (5 browser tests)
- the three `docs/PHASE_7_*.md` documents

**Changed (source):**
- `risk_engine.py` (v7 → v8)
- `risk_service.py`
- `decision_cycle.py`
- `opportunities.py`
- `trading_config.py`
- `cost_evidence.py`
- `api.py` (static-module allowlist)
- `web/modules/risk.js`, `decision_cycle.js`, `state.js`
- `web/app.js`, `web/styles.css`

**Changed (tests):** see §4.

## 3. Derived parameters

No parameter existed before Phase 7. These are derived, documented and fixed in `RiskPolicy` and `CorrelationParameters`:

| Parameter | Value | Basis |
|---|---|---|
| `max_open_positions` | 4 | 2% daily ÷ 0.5% per trade |
| `max_currency_risk` | 1.5% | 3 × per trade; below the 2% daily limit |
| `max_correlated_risk` | 1.5% | 3 × per trade |
| `correlation_threshold` | 0.70 | Conservative (upper) 95% Fisher bound |
| Correlation data | H1, 500 bars, ≥ 250 returns, ≤ 3 h stale | About three weeks of hourly returns; minimum for a stable estimate |

A change to any of these needs separate approval. The saved trading-configuration preferences are compared with them and never applied.

## 4. Test report

### 4.1 New tests

- **Phase 7 tests:** 91 non-browser tests and 5 browser tests. All synthetic.
- **Coverage:** all four strategies, each with:
  - valid;
  - missing costs;
  - conflicting exposure;
  - boundary;
  - invalid or stale inputs.
- **Allocation:** permutation invariance across all 24 orders.
- **Persistence:** temporary v7 journal only.

### 4.2 Changed existing assertions

Each change is justified; none was deleted or skipped.

| Test | Change | Justification |
|---|---|---|
| `test_risk_safeguards::test_unestablished_costs_prevent_verified_sizing` | `"order_calc_profit" not in fake.calls` replaced by: the calculator ran at the **broker minimum**, the dependent checks are listed as blocked, and the per-trade reason is categorised `BLOCKED_BY_COSTS` | The masking fix requires the calculator at the volume bounds. No actionable volume is still asserted |
| `test_risk_safeguards::test_production_default_never_yields_a_volume` | Margin `unverified` → `passed` in bounds mode | Margin is now evaluated independently and passes even at the price-risk-only maximum. The status stays UNVERIFIED |
| `test_risk_corrections::test_unverified_costs_prevent_approval_although_all_else_passes` | Margin removed from the unverified list; asserts margin `passed` (bounds), exposure `unverified`, and the blocked checks | Same reason |
| `test_p62a_risk::test_m4_versions_are_reported_and_stable` | Version 7 → 8 | Engine version bump |
| `test_r45_fixture_costs::test_an_unsupported_holding_timeframe_is_rejected` | "M15" removed from the rejected list (M5, M30, W1, "" still rejected); new test confirms M15 is supported **without** a proposed value | Requirement change: M15 is the only decision-eligible timeframe |
| `test_cost_policy::test_readiness_with_complete_synthetic_terms_is_possible` | Complete synthetic terms include a synthetic M15 holding; new assertions show that without it, approval is not possible for instruments with a negative swap | Readiness now covers M15 |
| `test_r45_opportunities::test_trusted_exposure_with_no_positions` | `unenforced_preferences` → `enforced_limits` | The limits are enforced now |
| `test_trading_config` and `test_browser_redesign` | `max_open_positions` `awaiting_approval` → `conflict` (saved 5 vs enforced 4) | The limit is enforced now |

Fixture helper `risk_fixtures.synthetic_terms` gained an optional `holding_timeframes` argument. Its default is unchanged (H1/H4/D1).

### 4.3 Regression

The final results are recorded in §5.

## 5. Verification results

All results below are from the final working tree, run on 5 December 2026.

| Check | Result |
|---|---|
| Full regression, Python 3.13.3 | **6,053 passed, 1 skipped, 0 failed** (exit 0, 28 min 12 s) |
| Full regression, Python 3.11.8 | **6,053 passed, 1 skipped, 0 failed** (exit 0, 29 min 30 s) |
| Skipped test | `test_journal_store.py:107`, which needs POSIX `chmod` and so is always skipped on Windows; it was skipped before Phase 7 too |
| Phase 7 targeted suites (91 non-browser + 5 browser) | **96 passed** |
| `ruff check src tests` | All checks passed |
| `ruff format --check src tests` | 285 files already formatted |
| `node --check` (all 30 web JavaScript files) | 0 failures |

**Baseline before Phase 7:** 5,956 passed. Of the 97 extra tests, 96 are the new Phase 7 suites; the rest are new tests added to existing suites (§4.2).

## 6. Independent review

An independent read-only reviewer (a separate agent, with no file changes and no Git) reviewed every changed source, frontend and test file, against the invariants in §1.

**Findings:** 0 CRITICAL, 0 HIGH, 2 MEDIUM, 6 LOW. Every finding was corrected.

**Invariants the reviewer confirmed:**
- the status rule (exposure included);
- lower-only allocation;
- no volume without costs;
- unknown correlation is never zero;
- untrusted exposure leaves the resolver's WAIT in place;
- the engine is pure;
- no M15 value is invented;
- the changed assertions are justified.

| # | Severity | Finding | Correction | Regression test |
|---|---|---|---|---|
| 1 | MEDIUM | Allocation skipped open items whose risk was unbounded or unverified (a stop-loss removed between reads went undetected, because only the counts were compared) | Unbounded open exposure rejects every candidate (`RISK_LIMIT`). Unverified risk, or open risk differing from each RE read by more than 0.01, makes every candidate UNVERIFIED | `test_review_m1_*` (2) |
| 2 | MEDIUM | Allocation checked every currency in the existing exposure, so an unrelated over-exposed currency rejected all proposals | Only the proposals' own legs are checked, as in the RE | `test_review_m2_an_unrelated_currency_breach_does_not_reject` |
| 3 | LOW | In bounds mode, a calculator or reconciliation failure at the maximum volume was labelled "blocked by costs" | Passed through as an independent `CALCULATION_INCOMPLETE` unverified item | `test_review_l3_a_ceiling_calculator_failure_is_not_blocked_by_costs` |
| 4 | LOW | Allocation reason text depended on input order (outcomes did not) | The combined set is processed in canonical (symbol, side) order | `test_review_l4_reason_text_is_permutation_invariant` |
| 5 | LOW | A malformed "estimated" correlation was treated as correlated, so a verified breach could come from missing evidence | Treated as unknown (UNVERIFIED `CORRELATION`), consistent with allocation | `test_review_l5_a_malformed_estimate_is_unknown_not_a_breach` |
| 6 | LOW | An open item with an unknown side on the same instrument counted as not correlated | Unknown side means correlation unknown (defence in depth: `_daily` already makes such risk unverified) | Covered by code review; not reachable through the read path |
| 7 | LOW | Allocation compared rounded RE amounts with a 1e-12 tolerance | Half-cent slack (`_SLACK = 0.005`) | `test_review_l7_*` |
| 8 | LOW | The frontend computed the open-position count itself | The backend publishes `exposure.open_count_with_proposal`; the UI shows it verbatim | `test_review_l8_the_backend_publishes_the_open_count` |

## 7. Security and scope confirmation

- Execution remained **DISABLED**; no order path was added.
- No live trade was placed or modified, and the live Exness account was not used.
- No credentials or secrets were requested or exposed, and no account information was sent anywhere.
- The shadow scheduler was not activated. No automatic decision loop was added: the cycle stays on request only.
- No service was restarted or deployed. No Windows networking or logging was changed, and no paid service was used.
- **No external provider call** was made:
  - correlation uses the existing read-only bar path, and only FakeMT5 in tests;
  - no Gemini work was done and no ML model was built.
- **No production journal or database migration** was made. Persistence tests use throw-away v7 journals in temporary directories.
- **No Git command** was run.
- **No real cost evidence** was collected and no cost terms were configured; synthetic fixtures are labelled as test data.
- **D15 and D16 remain PENDING.**

## 8. Outstanding items

- **D15:** real cost-evidence collection.
- **D16:** reconciling `costs/` with the production gate.
- **Approval of an M15 holding value.**
- **Optional production v7 or registry migration:** needs separate authorisation.
- **Phase 7 acceptance:** this is the user's decision.

## 9. D15/D16 addendum (5 December 2026)

**Authority:**
- the D15/D16 brief, which authorised the backend, frontend, test and documentation work, with targeted tests only;
- the follow-up brief to review Codex's collector and correct the configuration to Exness Standard Cent / USC.

**Detail:**
- [D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md](D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md);
- methodology §9;
- the matrix D15 and D16 tables.

### 9.1 Summary

- **D16: implemented and tested.** The Risk Engine's only cost source is now the user-approved cost-policy registry, which already existed in the production v6 journal. It is read through `ProductionCostGate`, fail-closed.
  - `costs/` research evidence reaches the registry only through `costs.admission.admit()`, which produces PROVISIONAL records, never VERIFIED. Approval needs your decision with the converted value typed back.
  - No parallel gate exists, `COST_TERMS` stays empty, and the engine's own checks still decide.
- **D15: partial.** Codex's collector was reviewed and corrected (§2 of the collector document) and run once, read-only.
  - **Collected:** USC, cent unit confirmed by tick values, leverage, and full specifications, swap and illustrative margin for EURUSDc, GBPUSDc and USDJPYc, plus 23 other forex symbols.
  - **Not conclusive:** the Standard Cent account type.
  - **Not verified:** commission (official page HTTP 403 to automated retrieval) and slippage.
  - **Stale:** spreads (market closed).

### 9.2 Files

**New:**
- `src/johanna/cost_gate.py`
- `src/johanna/costs/admission.py`
- `tests/test_d15_d16_cost_gate.py`
- the capture files under `artifacts/mt5-cost-evidence/`

**Changed:**
- `cost_policy.py` (`approved_records`)
- `risk_engine.py` (`RiskInputs.cost_source`, reported only)
- `risk_service.py` (gate or static terms; `cost_snapshot`; a `costs` setter)
- `application.py` (gate wiring; readiness `cost_gate`)
- `operations.py`
- `strategy_coordination.py` (note text)
- `web/modules/cost_risk.js`
- `tests/test_browser_p7.py` (+2)
- **Codex files:** `scripts/collect_mt5_cost_evidence.py` (corrected), `tests/test_mt5_cost_collector.py` (fixture corrected, +12 cases), `docs/D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md` (rewritten)
- the three Phase 7 documents

**Changed existing assertions (Codex's tests only; both justified by the configuration correction):**
- `test_cent_currency_mismatch_refuses_evidence_collection` → `test_standard_or_other_currency_accounts_are_refused` (USC is now required; USD, EUC, EUR and empty are refused);
- commission `PENDING_REVIEW` → `UNVERIFIED` (Standard-account terms are no longer cited).

No other existing test was changed, skipped or deleted.

**One defect found during this work:** a conflict between two approved registry records made `proposed_terms()` raise, which would have dropped *all* terms as a registry error. Fixed with `approved_records()`: the gate now excludes only the conflicting records and names the conflict (`test_conflicting_approvals_exclude_both_records`).

### 9.3 Targeted test results

**Scope:** targeted tests only. The full regression suite was **not** run, as instructed. Full-regression verification is not claimed for this change.

| Check | Result |
|---|---|
| Targeted suites (31 files), Python 3.11.8 | **806 passed, 0 failed** (exit 0, 3 min 29 s) |
| Targeted suites (31 files), Python 3.13.3 | **806 passed, 0 failed** (exit 0, 3 min 19 s) |
| `ruff check src tests scripts` | All checks passed |
| `ruff format --check src tests scripts` | 297 files already formatted |
| `node --check` (all 30 web JavaScript files) | 0 failures |

**Command (each interpreter):** `python -m pytest -q -p no:cacheprovider <files>`

**Files:**
- **D15/D16:** `test_d15_d16_cost_gate` (83), `test_mt5_cost_collector` (25).
- **Cost:** `test_cost_evidence`, `test_cost_policy`, `test_costs_calculator`, `test_costs_components`, `test_costs_integration`, `test_costs_storage_reporting`.
- **Risk:** `test_risk_engine`, `test_risk_safeguards`, `test_risk_corrections`, `test_risk_api`, `test_p62a_risk`.
- **Phase 7:** `test_p7_risk_intelligence`, `test_p7_allocation`, `test_p7_correlation`, `test_p7_api_persistence`.
- **R-Phase 4/5:** `test_r45_api`, `test_r45_fixture_costs`, `test_r45_opportunities`, `test_r45_pipeline`, `test_r45_review_corrections`.
- **Application and journal:** `test_application`, `test_operations`, `test_decision_journal`, `test_p51_review`.
- **Browser:** `test_browser_p7` (7), `test_browser_phase3_frontend`, `test_browser_r45_decision`, `test_browser_risk`, `test_browser_timeframe_eligibility`.

**Intentionally not run:** the rest of the suite (strategy, analysis, T-phase, replay, shadow and other browser suites), whose code was not changed.

### 9.4 Safety confirmation

- **Live account:** the collector attached read-only to the already-running terminal, as the follow-up brief instructed. It read specifications, quotes and the margin calculator only.
  - **Not called:** `order_send`, `order_check`, history functions, `symbol_select`, or any settings change.
  - **Never stored:** login, holder, balance, equity or server name (a scan confirmed this).
- **Not done:**
  - no trades;
  - no credentials;
  - no production database written or migrated (the production journal stays at v6; registry tests used temporary journals);
  - no execution enabled;
  - no scheduler or automatic decision loop;
  - no deployment or restart;
  - no paid services;
  - no Gemini or ML work;
  - no Git commands.
- **External calls:** the only ones were HTTP fetches of five public Exness pages, which carried no private data. All were refused with HTTP 403.
- **Gemini:** remains on hold.

## 10. Independent D16 review and status reconciliation (5 December 2026)

**Authorship correction.** The D15/D16 work described in later briefs as Codex's was largely done by Claude in this session:
- the Standard Cent / USC corrections;
- the capture;
- the D16 gate, bridge and frontend;
- the conflict fix;
- the 806-test runs;
- the roadmap APPROVED entries.

Codex wrote the first collector version. This review was therefore done adversarially, by inspection and targeted tests.

**D16 review:** every requirement PASS (collector document §10). Findings, all fixed with regression tests:
- **R1 (MEDIUM):** conflicting holding approvals silently resolved to the later one. Now both are excluded and named.
- **R2 (LOW):** the gate view lacked `lot_units`.
- **R3 (documentation):** the 5–7.5 h M15 range was not implementation-backed; corrected.
- **R4 (gap):** no operator workflow exists for recording and approving evidence.

**Recommendation:** accept D16 independently of D15. Acceptance approves the pathway, not any value.

**Status vocabulary, now used consistently:**
- **authorised:** the user allowed the work;
- **implemented**;
- **tested:** targeted tests;
- **accepted:** the user's decision that requirements are met;
- **production approval:** the user's registry approval of a real evidence record.

**Reconciled statuses:**
- **D16:** authorised, implemented and tested; acceptance pending (recommended); no production approvals.
- **D15:** authorised and partly implemented; not acceptable yet; PENDING.
- **Phase 7:** not fully accepted. CE-6 remains BLOCKED.

**Roadmap correction:**
- D15 and D16 were set back from APPROVED to PENDING. The earlier entries conflated implementation authorisation with acceptance.
- The notes now state each dimension. The decision dates were cleared, because no acceptance decision has been made.

**Targeted tests for this review:** see §10.1.

### 10.1 Targeted tests (review)

**Scope:** targeted tests only. The full regression suite was not run.

| Check | Result |
|---|---|
| Targeted suites (31 files, 811 tests), Python 3.13.3 | **811 passed, 0 failed** (exit 0) |
| Same, Python 3.11.8 | **810 passed, 1 failed**. The failure was `test_browser_r45_decision::test_m15_cycle_shows_review_manual_with_research_context`. |
| That test, re-run alone before the fix (3.11.8) | 4 passed, 1 failed in 5 runs: intermittent |
| After the test-helper fix | 10 of 10 passed (3.11.8); 10 of 10 passed (3.13.3); `test_browser_r45_decision.py` 9 of 9 on both |
| `ruff check` / `ruff format --check` (src, tests, scripts) | clean / 297 files formatted |
| `node --check` (30 web files) | 0 failures |

**About the failure:** it was a race in the existing test helper `_run_cycle`, not a product defect. The helper changes the pair, which re-renders the panel, and then clicked the research checkbox immediately. A click landing mid-render found no element.

The helper now waits for the checkbox and clicks until it is checked. No assertion was relaxed. The decision-cycle code was not changed by D15/D16.

The new tests in this review (+5): four `test_review_*` in `test_d15_d16_cost_gate.py`, and `test_d16_excluded_records_are_listed_with_their_reason` in `test_browser_p7.py`.
