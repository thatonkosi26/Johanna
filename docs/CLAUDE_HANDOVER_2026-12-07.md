# Johanna — Claude Handover (2026-12-07)

## Purpose and status vocabulary

Johanna is a forex research and decision-support platform. It combines market-data adapters, four-strategy analysis, a coordinator, a deterministic Risk Engine, a manual-review decision path, a web dashboard, research cost evidence, and an offline replay framework. The repository contains trading-platform adapters, but **execution is disabled**; implementation or a state named `APPROVED_FOR_MANUAL_REVIEW` does not mean an order was authorised or placed.

This handover distinguishes **implemented**, **tested**, **executed**, **reviewed**, **accepted**, and **pending**. A passing test does not grant operational permission. No account identifiers, holder details, balances, equity, credentials, or terminal/server names are included here.

## 1. Project and architecture snapshot

- Strategy analysis and the coordinator produce research candidates. The Risk Engine independently checks construction, broker terms, costs, risk, margin, exposure, and allocation.
- The decision cycle is on demand. The final resolver can produce a manual-review state, wait, reject, or no-trade. It does not place orders.
- Cost evidence is kept separate from production policy. Research evidence is admitted as provisional, then requires a user's explicit registry decision; the production gate fails closed.
- Offline replay and data conversion exist, but the current replay framework is not an M15 replay for TC2, BR1, RR3, and LS1. Empirical replay is governed by the validation plan and its separate approvals.
- The dashboard reports backend results; it does not calculate risk or costs independently.

## 2. Phase 4, Phase 5, and Phase 6

### R-Phase 4 and R-Phase 5

The implementation report records separate user acceptances dated 5 December 2026:

- **R-Phase 4 — Opportunity Detection and Ranking:** implemented, the report records all 15 criteria passing, regression and review complete, and user acceptance recorded.
- **R-Phase 5 — Decision Intelligence:** implemented, the report records all 24 criteria passing, regression and review complete, and separate user acceptance recorded.

These acceptances do not authorise deployment, a production journal migration, trading, or cost approval. The R-Phase 5 journal-v7 work remains staged; production journal schema is v6.

### Phase 6 / Gemini

The roadmap's Phase 6 is **ML and time-series validation**. Gemini is documented as a separate proposed workstream; the relationship and sequencing require an explicit roadmap decision. No Gemini integration or ML meta-model has been implemented. The current intelligence service is an inert refusing placeholder, the feature flag is false, and no provider call or key is required by this handover.

The investigation/design records recommendations, not blanket implementation authority. DQ-1 to DQ-5 were investigated; the DQ-1 to DQ-5 document labels several items ready or partially resolved for user decision. Separate preserved design decisions include a shadow-only research store (Design C), persistence before use, fail-closed `CONTEXT_STORE_UNAVAILABLE`, provenance/event-selection rules, and evaluation/claim limits. None means a Gemini call, enforce mode, provider account, billing, or production migration is authorised. Gemini remains on hold pending its prerequisites, decisions, and explicit authorisation.

## 3. Phase 7 and production status

Phase 7 cost/risk engineering and frontend integration are reported as implemented and tested; the user has reported those engineering/frontend deliverables accepted. **Phase 7 as a whole is not fully accepted.** Its own acceptance/implementation records leave CE-6 (complete real D15 cost evidence) blocked, and separate D15/D16 and production evidence decisions remain material. These different acceptance scopes must not be collapsed.

Current production boundaries recorded in the project documents:

- Production `COST_TERMS` is empty; there are no approved real cost records. Relevant proposals therefore remain cost-unverified/fail-closed.
- Production journal schema is v6. No migration is authorised by this handover; journal-v7 work for R-Phase 5 is staged only.
- Execution remains disabled. No automatic decision loop, scheduler activation, deployment, or restart is authorised.
- `APPROVED_FOR_MANUAL_REVIEW` is a human-review state, not an order or execution permission.
- Gemini and ML remain unimplemented/on hold.

The Phase 7 implementation report describes D15/D16 as pending as of its 5 December reconciliation. For this handover, the later user instruction is the controlling status: **D16 was accepted based on the user's supplied self-review and test report.** This Codex handover did not repeat an independent source audit, and does not claim one. D16 acceptance concerns the integration pathway, not approval of any cost value. D15 remains pending.

## 4. D15 and D16 cost evidence

### D15 — evidence for Exness Standard Cent / USC

The intended research configuration is Exness Standard Cent with account currency USC. The account type is indicated by available evidence but is **not conclusively verified** by MT5 fields. The collector's evidence is research evidence and never configures production automatically.

The stored `session-1` quote file records a bounded four-hour sample on 7 December 2026, with 17 observations per instrument at 900-second intervals. All 17 quotes per instrument are marked `OBSERVED`; the observed spreads in this session are EURUSDc 0.6 pips, GBPUSDc 0.8 pips, and USDJPYc 1.0 pip. The session was recorded during early Asian market hours. These are single-session sampled observations, not a general typical-cost claim or a historical spread series. No `session-2` evidence file is present in the inspected `artifacts/mt5-cost-evidence` inventory, so completion of a second collection is unconfirmed.

Other open D15 evidence:

- Standard Cent commission: unverified; do not substitute Standard-account terms.
- Slippage: the user-approved provisional research assumption is 1.5 pips adverse per execution (3.0 pips round trip). This is an assumption, not an observed fill statistic or a production-approved cost record.
- Holding period for M15 swap estimates: unresolved; no observed M15 holding-duration evidence or approved M15 value exists.
- Standard Cent account-type confirmation and approval of real records remain outstanding.

The 5 December quote snapshot had stale Friday-close quotes and is not a market-hours spread sample. The 7 December session-1 sample is the market-hours evidence described above.

### D16 — integration and manual approval boundary

D16's pathway is: research evidence → admission as `PROVISIONAL` → append-only registry record → explicit user approval with the converted value typed back → `ProductionCostGate` snapshot → Risk Engine revalidation. Evidence is never promoted automatically. The gate fails closed for missing, expired, out-of-scope, conflicting, synthetic-by-default, or otherwise invalid evidence. Spread, swap, instrument specifications, and conversion rates are not admitted as duplicate costs.

All engine monetary outputs are in USC. The documented conversion rules include USD-to-USC at 100 USC per USD and per-side-to-round-trip multiplication by two; conversions and units remain explicit. The Risk Engine rechecks currency/fingerprint, scope, lot size, effective date, and expiry. D16 acceptance approves this pathway only; it does not populate production `COST_TERMS` or approve D15 values.

## 5. M15 historical data and six-request result

### What is available

The saved recent-history reports show 2,000 returned M15 bars for each of EURUSDc, GBPUSDc, and USDJPYc. Those bounded samples passed their ordering, duplicate, and OHLC checks and had populated `spread` fields. The spread field does not establish historical ask prices, executable-side spread, or spread units suitable for replay costs. The reports' coverage verdict is inconclusive; a recent sample is not a complete historical dataset.

Earlier position probes found:

| Symbol | Successful sampled positions | First observed failed sampled position |
|---|---|---:|
| EURUSDc | through 98,304 | 106,496 |
| GBPUSDc | 65,536 | 73,728 |
| USDJPYc | 65,536 | 73,728 |

Failed requests returned `NONE` with error `-1` (`Terminal: Call failed`). `-1` is generic failure evidence, not proof of unavailable broker history. Probes are point samples and do not establish continuous coverage or an oldest available candle. A prior user-observed 100,000 Max-bars value is not programmatically verified and does not prove causation.

### Six-request reproducibility check

The saved reproducibility report and the fixed implementation agree on exactly six sequential `copy_rates_from_pos` requests, each for one M15 bar, in this order:

| # | Symbol | Position | Earlier broad outcome | Saved outcome |
|---:|---|---:|---|---|
| 1 | EURUSDc | 98,304 | NONEMPTY | NONEMPTY |
| 2 | EURUSDc | 106,496 | NONE | NONE |
| 3 | GBPUSDc | 65,536 | NONEMPTY | NONEMPTY |
| 4 | GBPUSDc | 73,728 | NONE | NONE |
| 5 | USDJPYc | 65,536 | NONEMPTY | NONEMPTY |
| 6 | USDJPYc | 73,728 | NONE | NONE |

The report records **6/6 broad-status matches: REPRODUCIBLE**. This establishes reproducibility of these six sampled outcomes at that run time only. It does not establish why `NONE` occurred, prove the Max-bars setting caused it, demonstrate continuous coverage, or prove older broker history is absent.

Static review of the current reproducibility path confirms the fixed six-row matrix and one-bar count; it does not invoke the recent sample, boundary mode, search, or retries. It checks exact-symbol metadata/visibility and only queries already-visible exact symbols. It does not call `symbol_select`, account-information APIs, history APIs other than the six fixed bar requests, trading APIs, or terminal-setting mutation APIs. The saved report contains status and market-data observations, not account identifiers, holder information, balances, equity, or server names. This Codex milestone did not execute the diagnostic or make MT5 calls.

### Replay readiness and holding periods

No complete replay-ready M15 dataset has been established for these three instruments. In particular, continuity, source provenance, time conversion, price-side semantics, executable-side historical pricing, and sufficient warm-up coverage have not been validated. Existing H1/H4/D1 data must not be treated as M15 evidence. The holding-period specification requires 661 valid M15 warm-up candles and an approved period/data protocol; that requirement is not evidence that the required M15 data exists.

TC2, BR1, RR3, and LS1 have no time-based exit or explicit maximum holding rule in their present design. No observed replay-duration statistics are available. Strategy-specific independent M15 replay remains future work; no common or strategy-specific M15 holding estimate is approved. Shorter assumptions could underestimate negative swap if actual positions last longer.

The M15 holding-period research specification is a research plan, not an implementation or replay approval. It requires separate strategy/instrument analyses, explicit stop/target fill and gap/censoring rules, spread/cost treatment, sample sufficiency, and separation of development from out-of-sample evaluation.

## 6. D11, D12, and empirical-validation approvals

The empirical validation plan/register is accepted as documentation only under D-EV-1. Its own record says D-EV-2 through D-EV-21 and all Tracker approvals remain pending. The current readiness/specification records identify:

- **Tracker D11:** the existing H1 registration/replay sequence is not general M15 authority. No M15 registration or replay is approved.
- **Tracker D12:** formal acceptance of the baseline evaluation protocol remains pending. M15 needs its own accepted periods/protocol; H1 approval is not M15 approval.
- **D-EV-2/DATA:** symbol/timeframe data scope and exports pending.
- **D-EV-3:** M15 periods, warm-up/data freeze, and formal period decisions pending.
- **D-EV-5:** episode identity rules pending.
- **D-EV-11:** replay extension pending.
- **D-EV-17:** coordinator implementation fingerprint prerequisite pending for confirmatory replay.
- **D-EV-19:** spread and execution-cost accounting specification pending.
- Related analysis, benchmark, cost-grade, and OOS decisions (including D-EV-4, -6 to -10, -16, and -20) also remain pending as recorded in the validation register.
- **D15** cost evidence and **D16** production pathway are separate from the authority to conduct historical M15 replay. D16 does not approve replay or a cost value.

Do not infer authorization from code completion, tests, a saved diagnostic, or H1 decisions. A controlled M15 replay requires the data/protocol/replay prerequisites and explicit registration/run authority to be resolved first.

## 7. Verification completed for this handover

| Check | Result |
|---|---|
| Focused `tests/test_diagnose_m15_history_availability.py` (Python 3.11.8) | **69 passed** |
| Full pytest suite (Python 3.11.8) | **5,991 passed, 18 failed, 237 errors, 1 skipped** out of 6,247 collected; overall failed. The errors are dominated by browser harness WebSocket connection resets; failures include 17 `test_trend_integration.py` cases and one browser chart preference case. Non-browser journal/keepalive/recency errors also occurred. No unrelated failures were fixed. |
| Full pytest suite (Python 3.13.3) | **Collection blocked:** 6,178 items discovered, then import error because NumPy is absent from `.venv`; no dependency was installed. |
| Ruff lint (`ruff check .`) | **Passed** |
| Ruff format (`ruff format --check .`) | **Passed:** 393 files already formatted |
| Frontend JavaScript syntax (`node --check src/johanna/web/app.js`) | **Passed**; no `package.json` or standalone JavaScript test runner was found. Browser tests are included in the failed 3.11 full suite and did not pass in this environment. |

The focused diagnostic suite passed under Python 3.11.8. The full-suite results are not clean and must not be represented as a passing regression gate.

## 8. Claude implementation ownership and completion rule

Claude owns the remaining **authorized** development through completion of the current phase, its independent review and acceptance evidence, and the next-phase readiness assessment. Ownership covers backend architecture and code, frontend implementation/integration, APIs, persistence/research storage, data validation, strategy/replay integration, risk/cost integration, operational visibility, failure recovery, tests, documentation, and independent review. Claude must not stop after writing plans or mock screens where an approved production-safe implementation is possible.

For every register item below, Claude should reconcile the status against current source, tests, reports and later user decisions before changing code. The older `JOHANNA_OUTSTANDING_WORK_REGISTER.md` is dated 21 November with amendments through 4 December; several rows are superseded by later Phase 4/5, Phase 7 and D15/D16 records. Preserve valid history, but do not repeat completed work. Implement safe isolated work with temporary stores and test doubles while external approvals are pending. Keep production writes, MT5 interactions, deployment and other gated actions disabled until authorized.

**A phase is not complete** merely because implementation exists or focused tests pass. Require backend/frontend/API/data-flow integration as applicable, failure-path tests, full Python regressions on both supported interpreters, Ruff lint and format, frontend/JavaScript tests, API/persistence and end-to-end coverage, independent review, satisfied acceptance criteria, updated documentation, and explicit user acceptance. If a test is unavailable or environment-dependent, record the evidence and get an acceptance rule; never hide or weaken it.

## 9. Outstanding-work register for Claude

The priorities below order the work; rows that require user or external evidence remain blocked at that boundary while Claude continues independent authorized engineering. Each row records current state, gap, dependencies, backend/frontend scope, tests and acceptance evidence.

### P0 — establish a trustworthy starting state and close known integrity/quality gaps

| Work item / state | Remaining work and dependencies | Backend / frontend scope | Required tests and acceptance |
|---|---|---|---|
| **R0 — Reconcile the project ledger.** Reports conflict or are stale: the old outstanding-work register predates later accepts; the 5 Dec Phase 7/D15/D16 table predates the later user-supplied D16 acceptance; the current milestone full suite is red. | Cross-check every open row in `JOHANNA_OUTSTANDING_WORK_REGISTER.md`, `JOHANNA_CURRENT_STATUS.md`, Phase reports, validation register, acceptance criteria and decision logs. Mark entries complete only with direct evidence; keep implementation, runtime deployment, independent review, acceptance and production approval separate. Ask the user only for decisions that cannot be derived from recorded evidence. | No product-code change initially. Update the authoritative status/handover documents after reconciliation. | A traceable ledger with source/evidence, owner, state, dependency, acceptance test, and approval boundary for every open task; no contradictory status or inferred approval remains. |
| **R1 — Clean regression baseline.** Current Python 3.11.8 run: 5,991 passed, 18 failed, 237 errors, 1 skipped. Failures include 17 `test_trend_integration.py` cases and one browser preference case; errors are dominated by browser WebSocket resets, with journal/keepalive/recency errors also seen. Python 3.13.3 collection stopped because NumPy is missing. | Triage each failure/error into product defect, test defect, browser/OS environment, or missing dependency. Repair in-scope product/test defects; do not mask failures. Make supported environments reproducible. Browser intermittents require decision D1/acceptance policy if infrastructure evidence shows they are environmental. | Likely both backend and frontend/test harness. No production changes are implied. | Complete full suites under Python 3.13.3 and 3.11.8; 0 unexpected failures/errors; document justified skips/flakes and reruns. Run API/integration, persistence, browser workflows, frontend JS checks, Ruff lint/format; preserve regression assertions. Independent review of failure classification and fixes. |
| **R2 — Phase 3 closure and known G9R-I1 integrity risk.** Row 38 of the older work register says coordinator/Phase 4 closure code is implemented and synthetically tested but awaits independent review and user acceptance. It also records a residual check gap: Phase 4 may not compare analysis symbol/timeframe to the requested symbol/timeframe. Revalidate current source before treating this as open. | Audit current coordinator and Phase 4 bindings against the latest D-ORCH-1/K1 decisions. Confirm/fix any mismatch between requested pair/timeframe and the returned analysis, preserve per-strategy failure isolation and fail-closed behavior. Obtain independent review and user acceptance. | Backend coordinator, analysis binding, Phase 4 validation; frontend only if error state/reason display is incomplete. | Tests for wrong symbol, timeframe, `as_of_utc`, context identity, malformed member and strategy errors; complete four-strategy end-to-end proposal/rejection paths; full regression. Acceptance: independently verified contract binding and user-recorded Phase 3 closure acceptance. Deployment/restart is separate. |
| **R3 — Earlier validation/acceptance work.** Legacy items P6.2b.8, B7.2, P6.2b.9, P6.2b.10 and related D1/D2/D3 have mixed stale states in older records. | Reconcile whether P6.2b.8/.9/.10 and B7.2 were formally accepted, whether B7.2 report placeholders remain, and whether the browser backlog issue is resolved. D1 is a user decision among environment investigation, accepted environmental rule, or continued blocking. D2 is formal acceptance/request changes. D3 deployment/restart requires user action. Do not deploy or restart on inference. | Backend report/status and browser harness if gaps remain; UI only if B7.2 criteria remain incomplete. | Acceptance-specific tests and report completion; browser diagnostic/re-run evidence; explicit user decisions where listed. No restart/deployment without separate approval. |

### P1 — finish the currently active research, cost and risk work before phase advancement

| Work item / state | Remaining work and dependencies | Backend / frontend scope | Required tests and acceptance |
|---|---|---|---|
| **R4 — M15 historical data pipeline.** Recent 2,000-bar samples exist; continuous, replay-ready coverage and executable-side historical prices do not. The six-request point pattern is reproducible, cause unknown. | Resolve exact M15 source/provenance and acceptable coverage, timezone, bar-open convention, warm-up and split dates under D-EV-2/-3 and Tracker DATA. The present inspector/converter path is not M15-complete. MT5 checks/exports require separate approval. Do not infer continuous history or use H1/H4/D1 as substitutes. | Extend offline inspector/converter and validation only after scope/method decisions; isolated research storage and data-quality reporting. Frontend may add read-only readiness/quality visibility if required by approved workflow. | Synthetic and sample-file tests for exact symbol/TF, UTC conversions, OHLC, ordering, duplicates, closure-aware elapsed gaps, provenance/hash, spread semantics, missing bars, no silent repair, and isolation from production stores. Acceptance: approved M15 data contract, reproducible validation, per-instrument readiness; external data evidence separately approved. |
| **R5 — M15 holding-period study and independent replay (12 cells).** No observed duration distribution or approved M15 holding assumption exists; the strategies have no time exits. All 12 strategy/instrument cells are not ready. | Requires D-EV-2/-3/-5/-11/-17/-19 and D11/D12 route decisions; sufficient continuous M15 data; frozen strategy versions, periods, episode identity, fill/spread/gap/censoring rules, and explicit registration/run authority. Do not add a maximum holding period or convert a replay statistic automatically into a cost term. | Extend replay engine for independent TC2, BR1, RR3, LS1 signals and lifecycle/exit records; preserve stop/target and Risk Engine semantics. Add isolated research result storage and, if approved, a read-only result viewer. | Unit/property tests for signal causality, next-bar execution, stop/target/gap/same-bar ambiguity, costs, missing candles, censored open trades, determinism, prefix invariance and instrument identity; API/storage tests if exposed; full dual-version regressions and independent replay/data review. Acceptance: each cell reports counts, censored trades, duration quantiles and limitations; no result promoted without separate D15/D16 decision. |
| **R6 — D15 evidence completion.** One market-hours session is recorded; second session unconfirmed. Standard Cent account type is indicated, not conclusive; commission is unverified; slippage is provisional; M15 holding input is absent. | Need user-supplied account-type confirmation, dated Standard Cent commission evidence, any further market-hours captures (separately authorized MT5 interaction), a resolved M15 method/value, and user's evidence decisions. The 1.5-pip-per-execution slippage value is a provisional model, not an observed fill or production approval. | Evidence ingestion/validation and operator visibility can be implemented in isolated research/test flows. Keep production gate closed. Any live collection or production record approval remains gated. | Tests for evidence provenance, stale/invalid quotes, exact symbols, account-currency unit conversions, expiry/fingerprint/scope and fail-closed behavior. Acceptance: independently reviewed evidence packet and explicit user decision for each record; no substitution from Standard account terms. |
| **R7 — D16 operator workflow gap.** The pathway is accepted by the user based on supplied self-review/test evidence, but the existing D15/D16 report notes no operator UI/API for recording and approving evidence. D16 acceptance is not production cost approval. | Determine whether a safe operator workflow is within the requested D16 product scope. Build against temporary journals first. A production write API/UI or schema change needs explicit approval and must preserve append-only audit, typed-back converted values, authorization, and no automatic approval. | Backend API/service validation and registry command path; frontend evidence review, conversion display, explicit approve/reject controls, provenance, expiry/conflict/exclusion reasons. | API/UI contract, auth and negative tests, temporary-database persistence/migration tests, tampered-value and currency/fingerprint mismatch tests, duplicate/conflicting approvals, expiry, audit immutability, end-to-end approval and fail-closed tests. Acceptance: no evidence becomes approved without explicit authorized user confirmation; production enablement only after approval. |
| **R8 — Phase 7 final acceptance.** Cost/risk backend and frontend engineering are reported accepted; Phase 7 as a whole remains incomplete because CE-6/D15 and user production decisions are outstanding. | Reconcile the Phase 7 acceptance matrix with the user's latest decision record; complete CE-6 evidence and resolve M15 cost method; preserve the D16 acceptance scope. Do not modify `COST_TERMS`, production journal v6, or enable execution without explicit authorization. | Fix any remaining API/UI integration defects found during re-audit; otherwise avoid duplicating accepted implementation. Operator workflow is R7. | Run all acceptance-matrix tests, UI/API integration and database persistence tests; independent code review; explicit user phase acceptance. Acceptance is separate from evidence approval and deployment. |
| **R9 — TC-I2 / H1 baseline replay.** EURUSDc H1 c2 is marked ready for review in the old register, but was not registered/replayed; other combinations lack data. | Revalidate the c2 artifact and readiness report; D11 requires separate approval stages (canonical registry, dev registration/run, OOS registration, one OOS run). D12 formal protocol acceptance is pending. Data exports for other combinations require scope approval. | Replay registry and runner are implemented; extend only where approved scope requires. Frontend status/reporting only if needed. | Registration immutability, fingerprints, boundaries, one-time OOS claim, complete run/accounting and dual-version regression. No run until explicit stage-specific approval. |

### P2 — remaining approved direction, deferred roadmap and phase readiness

| Work item / state | Remaining work and dependencies | Backend / frontend scope | Required tests and acceptance |
|---|---|---|---|
| **R10 — Four-strategy rule/evidence maturity.** BR1/RR3/LS1 source exists with synthetic tests; parameters remain provisional/unvalidated. The older register identifies unresolved LS research question RQ-LS-3; TC-I4 stop-reference research and TC-I11/TC-I12 are proposals. | Validate every parameter and strategy rule against accepted research and outcomes. User decisions or registered research are prerequisites; do not tune on OOS data. Do not implement diagnostic gating or optional TC-I11/12 without a decision. | Strategy/backend changes and coordinator integration only after approved specs; frontend must expose per-strategy status/reason codes consistently. | Mirrored BUY/SELL, every reason code, malformed/missing inputs, no-lookahead/prefix invariance, Phase 4 cross-check, four-strategy end-to-end API/UI, independent review. Acceptance: spec/register and parameter approvals match versioned implementation; empirical claims require approved replay. |
| **R11 — H4 informational context for M15.** Option B was approved as a future direction, not implemented. | Scope and authorize a separate versioned implementation; ensure context can add cautions only and cannot become a universal veto or loosen eligibility. | Backend per-strategy context; frontend provenance/caution display. | Alignment/staleness/failure-path, no-veto/no-permission-increase, version/fingerprint and API/UI tests. Acceptance: independent review and explicit feature acceptance. |
| **R12 — Legacy timestamps, schema and deployment backlog.** Older work register flags shifted legacy collector timestamps, staged journal versions, deployed-vs-source differences, and prior report placeholders. | Reconcile current runtime/version state. D9 timestamp label/store migration, TC-I3 restart, journal v7 registration/migration, deployment/restart, deletion of void c2 intermediate (D13), and commit/push (D7) are not implied by implementation ownership; each destructive/production/runtime action requires its own user approval. D14 source-hash confirmation is a user/data-governance decision. | Only prepare reversible code/documentation and temporary-store tests while gated. No production database, restart, deletion or release action. | Migration dry-run/rollback and backup/immutability tests if later approved; compatibility tests; deployment smoke tests only after approval. Acceptance: explicit decision, reviewed migration plan and separately authorized execution. |
| **R13 — B7.3 and optional operational automation.** The old register marks B7.3 not started; shadow scheduler and monitoring/reconciliation/notifications are inactive and approval-gated. | Establish whether these roadmap items are in the current phase and obtain a scoped phase decision. No schedule or unattended activation by default. | Full API/backend and frontend workflows only after scope authorization; deactivation/kill switches and observability required. | Simulated lifecycle, idempotency, failure recovery, notification privacy, no-order assertions, browser/API end-to-end and recovery tests. Acceptance: approval, independent review, explicit activation decision; deployment separate. |
| **R14 — Phase 6 ML/Gemini.** Neither is implemented; Gemini is a separate proposed workstream and roadmap sequencing is unresolved. | Complete current Phase 7 and its acceptance first. Then resolve roadmap, provider/privacy/budget, source/licensing, DQ and evaluation approvals. Paid/provider calls remain separately authorized. | If approved later: provider abstraction, shadow persistence, API/UI status, audit and failure handling; do not put provider output above deterministic Risk Engine/resolver. | Offline contract tests first, then approved sandbox/provider integration tests, privacy/cost controls, fail-closed and persistence tests, independent review. No provider call until separately authorized. |

### User decisions and external evidence that remain gates

The following are dependencies, not engineering tasks Claude may silently decide:

- D1 browser/environment acceptance rule; D2 formal acceptance of any legacy items still open; D3 restart/deployment.
- D4/D11/D12 for baseline replay registration/run and protocol acceptance; M15-specific D-EV-2/-3 and experiment registrations remain distinct.
- D6 strategy parameters; D8 scheduler/monitoring activation; D9 legacy timestamp migration; D13 retention/deletion; D14 source-hash decision.
- D-EV-2 through D-EV-21 except D-EV-1, plus Tracker DATA/D11/D12 and any required data/replay/cost approvals, according to the current empirical register.
- MT5 access/history capture, account type/commission evidence, production `COST_TERMS` approval, production journal/database changes, execution, provider calls, deployment/restart, and unattended automation require their applicable separate approval.

Claude should continue safe offline implementation and test-double work that is clearly authorized and does not predetermine these decisions. If a dependency blocks a specific production or empirical action, continue independent work and present the smallest concrete decision request with the affected scope and evidence.

## 10. Ordered completion and next-phase readiness

1. Reconcile the source-of-truth status and work ledger; classify completed versus still-open legacy entries.
2. Triage the current red regression baseline and restore reproducible Python 3.11.8/3.13.3 environments; address product defects, browser environment failures, and test failures without relaxing assertions.
3. Complete the Phase 3 independent review and close any confirmed analysis/member identity gap; obtain the required acceptance.
4. Close remaining authorized backend/frontend/API integration and acceptance-matrix gaps in the current phase, including a decision on whether the missing D15/D16 operator workflow is in scope.
5. Resolve D15 evidence and the M15 data/protocol/replay prerequisites through explicit decisions; implement the M15 data and independent four-strategy replay stack after those requirements are frozen.
6. Complete independent review and full tests; update acceptance records, operational limits, and rollback/failure behavior.
7. Present a next-phase readiness assessment only after current-phase work is implemented, tests pass, independent review is complete, acceptance is recorded, and there are no unaddressed critical/high defects. Do not start ML/Gemini merely because the roadmap lists it next.

Readiness requires a verified code/data starting state, clean complete test baseline on both supported Python versions, frontend/API/integration/end-to-end coverage, Ruff checks, reviewed architecture and documentation, explicit decisions/dependencies, and user acceptance. Any skipped/flaky/environment-dependent tests must include evidence and a user-accepted rule.

## 11. Recommended reading order for Claude

1. This handover and the latest user decisions.
2. `docs/JOHANNA_OUTSTANDING_WORK_REGISTER.md`, `docs/JOHANNA_CURRENT_STATUS.md`, `docs/JOHANNA_EMPIRICAL_VALIDATION_REGISTER.md`, and `docs/JOHANNA_EMPIRICAL_VALIDATION_READINESS.md`; reconcile their differing dates/statuses.
3. `docs/PHASE_7_IMPLEMENTATION_REPORT.md`, `docs/PHASE_7_ACCEPTANCE_MATRIX.md`, `docs/PHASE_7_COST_AND_RISK_INTELLIGENCE.md`, and `docs/D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md`.
4. `scripts/diagnose_m15_history_availability.py`, `tests/test_diagnose_m15_history_availability.py`, `docs/M15_REPRODUCIBILITY_CHECK_SPECIFICATION.md`, and `artifacts/mt5-cost-evidence/m15-reproducibility-check/REPORT.md`.
5. Other M15 reports: `artifacts/mt5-cost-evidence/m15-boundary-probe/REPORT.md`, `artifacts/mt5-cost-evidence/m15-history-availability-rerun/REPORT.md`, `artifacts/mt5-cost-evidence/m15-history-availability/REPORT.md`, `docs/M15_SYMBOL_SPECIFIC_HISTORY_FAILURE_INVESTIGATION.md`, `docs/M15_HISTORICAL_COVERAGE_BOUNDARY_INVESTIGATION.md`, and `docs/M15_HISTORICAL_DATA_AVAILABILITY_REPORT.md`.
6. `docs/JOHANNA_M15_HOLDING_PERIOD_RESEARCH_SPECIFICATION.md`, the empirical validation plan/register, and `docs/JOHANNA_BASELINE_EVALUATION_PROTOCOL.md`.
7. `docs/R_PHASE_4_5_IMPLEMENTATION_REPORT.md` and the Phase 6 Gemini investigation/design/DQ reports.

## 12. Authorization boundaries

Claude's ownership is not authority to cross a separate approval boundary. Until the applicable approval is recorded, do not run MT5 diagnostics or request/collect/export market data; access accounts, account history or credentials; change terminal settings; place orders or enable execution; modify production cost assumptions; write/migrate production journals, databases or registries; activate schedulers or automatic decision loops; call Gemini/paid providers; train/deploy ML; deploy or restart services; delete research evidence; or claim user acceptance. Use offline fixtures, temporary stores and mocks for work that can proceed safely. Commits, pushes, or release actions are also not implied by this handover.

