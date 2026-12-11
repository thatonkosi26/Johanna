# Johanna — Current Status and Development Roadmap

**Authoritative central status document.**
**Last updated:** 2026-12-09 (Phase 7 closure cycle, later banner; earlier: approved-decisions implementation: DQ-A, D1, D2, D2b, D6, D14, M15 designs; banner below). Before that: 2026-12-08 (ledger reconciliation and G9R-I1). Before that: 2026-12-04 (Phase 3 closure cycle through the gate5–gate8 integrity corrections and Gate9 market-analysis binding: banner below). Before that: 2026-11-27 (roadmap Phase 1, Day 7: architecture foundation of Days 1–6, autonomy policy, activation evidence; §2.1, §3, §18, §24, §27; the full Phase 1 architecture is in `docs/JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` §12). Earlier: 2026-11-20 workday closeout (`docs/JOHANNA_TODAY_WORK_REPORT.md`)
**Maintainer rule:** see §25, *Document maintenance*.

> **Update 2026-12-09, roadmap decisions (owner; recorded by Claude).** Roadmap accepted in principle (RD-0). Decisions RD-1 to RD-9 are recorded in [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md) §23:
> - **RD-1:** the live-trading gates are named the Dry-Run Readiness Gate and the Live Execution Authorisation Gate.
> - **RD-2:** **DD-05 amended**: building scheduled M15 cycles is authorised; activation is not; the scheduler stays inactive by default.
> - **RD-3:** no paid Gemini calls; a budget proposal comes first.
> - **RD-4:** independent review is required for critical gates; none appointed yet.
> - **RD-5:** per-user risk preferences under Administrator hard limits (strictest applies).
> - **RD-6:** ZAR conversion source hierarchy with recorded provenance; fail closed.
> - **RD-7:** **multi-pair architecture approved** as a core requirement (six layers); status PARTIALLY IMPLEMENTED, not accepted (roadmap §8.10). Conflict found: the accepted cycle-level WAIT on any incomplete M15 member (owner decision).
> - **RD-8:** timeframe policy confirmed: M15 is decision-eligible (DD-06); H1/H4/D1 are context or research.
> - **RD-9:** default-deny authorisation; remediated in code 2026-12-09 (unclassified routes now answer 404 for everyone; every existing route keeps its level), requires independent review.
> - Phase 7 items unchanged and not accepted; `COST_TERMS` empty; execution disabled; no scheduler activated.
> - **Further decisions RD-10 to RD-16 (same day):**
>   - **RD-10:** per-instrument decision isolation. The proposal (`plans/2026-12-09_RD10_PER_INSTRUMENT_DECISION_ISOLATION_PROPOSAL.md`) is **approved in principle** and its owner decisions are resolved (RD-10.1 conservative exposure bound, RD-10.2 narrow allowlist, RD-10.3 integer contract versions with historical ids unchanged). **Implementation is deferred** until after the UI/UX and restructure completion and the Phase 7 reviews; nothing is implemented.
>   - **RD-11:** three instruments and the four-member limit kept; excluded instruments are now reported with reasons.
>   - **RD-12:** scheduler activation locked in the backend: `POST /api/shadow/scheduler` refuses enabling (403) and a stored "enabled" no longer resumes at start-up.
>   - **RD-13:** independent review stays outstanding for Claude's own changes.
>   - **RD-14:** external FX provider deferred.
>   - **RD-15:** no read-only real-account access.
>   - **RD-16:** MP-1 to MP-4 wait for the UI/UX and restructure completion and the Phase 7 reviews.
> - The default-deny (RD-9), scheduler-lock (RD-12) and exclusion-report (RD-11) code changes are **not accepted**; independent review is outstanding.

> **Update 2026-12-09, latest (roadmap reassessment; Claude).** The single authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md) (two pillars: Trading Engine primary, Desktop Platform supporting; workstreams 0–12; evaluation programme; acceptance gates A–G, distinct from Live Gate A/B). §17 below is kept as a superseded historical record; §16 and §18–§22 and §26 carry pointers. This document remains the detailed current-status record. The 2026-12-09 desktop transformation (restructure, authentication, workspaces, operating modes, account configuration, Gemini with mocks) is **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** (`JOHANNA_DESKTOP_TRANSFORMATION_REPORT_2026-12-09.md`). Phase 7 outstanding items unchanged; `COST_TERMS` empty; execution disabled.

> **Update 2026-12-09, later (Phase 7 closure cycle; Claude).** Full record: ledger §12–§13.
> - **F6:** `RISK_ENGINE_VERSION` 8 → 9 (ledger §13.1). **G9R-I1** gained F3 (snapshot and broker-symbol consistency) and G9R-1; 49 tests (§13.2). A final independent review found 1 medium and 7 minor issues, all fixed (§13.3).
> - **Regression (tree `587bffb0…`), reduced at the user's direction to one full run per interpreter (weaker than the three-run target; not equivalent):**
>   - 3.13.3: 6,453 passed, 1 skipped.
>   - 3.11.8: 6,453 passed, 1 skipped (rerun). The first 3.11 run is **invalid**: the disk filled (44 failed, 198 errors, mostly `OSError` creating pytest temp directories); not excluded.
> - **Final full runs on the current tree `1669a1dd…` (ledger §13.6):** 3.13.3 and 3.11.8, 6,476 passed and 1 skipped each, exit 0; D1 classification clean for both; the 22 swap tests and the D1-5 test confirmed in the JUnit XML. Evidence: `docs/evidence/phase7-closure-2026-12-09/`. Acceptance summary and D14 evidence: ledger §13.7.
> - **Changes after the `587bffb0…` runs (tree `1669a1dd…`, first targeted, then covered by the final runs):**
>   - D1-5 classifier fix: a bare `KeyboardInterrupt` in a traceback no longer marks a completed run as interrupted.
>   - 22 D15 swap regression tests (transcribed Exness Standard Cent specifications as a labelled synthetic fixture).
>   - Related suites: 705 passed on both interpreters. Ruff clean.
> - **Swap calculator:** verified correct for EURUSDc, GBPUSDc and USDJPYc (accepted by the user as a technical finding). No source change.
> - **Status:** Phase 7 **not complete** (D15 blocked externally). F6, G9R-I1, DQ-A, D1 and D2 await your acceptance; D14 awaits your confirmation. Nothing deployed, migrated, restarted or committed; no MT5.

> **Update 2026-12-09 (approved-decisions directive of 2026-12-08; Claude).** Full record: `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md` §4–§12.
> - **DQ-A built:** cost-evidence workbench (API `/api/costs/workbench`, Evidence page section) on **temporary journals only**. Production writes are disabled in code, and approval needs the typed-back value, a reason and matching reference terms. Independently reviewed, findings fixed; not accepted.
> - **D1 browser-failure policy in force:** a failure is ENVIRONMENTAL only with structured network evidence in the test's own window and a JUnit-proven passing individual re-run (`scripts/classify_browser_failures.py`).
> - **G9R-I1:** independently reviewed (verdict B), F1/F3/F4 fixed; **not accepted**. F6 resolved 2026-12-09: `RISK_ENGINE_VERSION` is **9** (ledger §13.1). Recorded shadow windows keep their r8 keys; new windows are keyed `|r9`.
> - **D2:** P6.2b.8/.9/.10 and B7.2 reconciled; no defects; no acceptance recorded. B7.2 report placeholders filled with dated evidence.
> - **D6 and M15:** documents only (`JOHANNA_D6_STRATEGY_PARAMETER_RESEARCH_PLAN.md`, `JOHANNA_M15_OFFLINE_DESIGN_2026-12-08.md`). No parameter changed, no export, no replay.
> - **D14:** root CSV SHA-256 = the recorded `83f60789…4489`; not asserted as confirmation.
> - **Regression (tree `afa1153c…`):**
>   - 3.13.3: 6,431 passed, 1 skipped.
>   - 3.11.8: 6,430 passed, 1 skipped, 1 ENVIRONMENTAL browser failure (`ERR_NO_BUFFER_SPACE`, individual re-run passed).
>   - Ruff and `node --check` clean.
> - **Unchanged:**
>   - D15 outstanding, `COST_TERMS` empty, so Phase 7 is not complete and Phase 6 stays deferred;
>   - nothing deployed or restarted;
>   - no MT5, provider or Git action.

> **Update 2026-12-08 (ledger reconciliation, regression triage, G9R-I1; Claude, under `docs/CLAUDE_HANDOVER_2026-12-07.md`).** The reconciled open-item ledger is now `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md`. It supersedes `JOHANNA_OUTSTANDING_WORK_REGISTER.md` for current status; the register is kept as history.
> - **Regression baseline repaired.** The 2026-12-07 red baseline had two causes:
>   - Python 3.13 collection failed because NumPy was not a declared test dependency (now in the `dev` extra);
>   - 17 `test_trend_integration.py` failures were a test-expectation defect, because the D16 coordinator cost-note wording was not mapped in the baseline comparison.
>
>   The browser, journal and keep-alive errors did not reproduce. Results are in ledger §3.
> - **G9R-I1 closed in source.** Phase 4 now refuses an analysis whose symbol or timeframe differs from the requested ones (check `analysis_identity`). It is implemented and tested, self-reviewed only, not accepted and **not deployed**. `RISK_ENGINE_VERSION` ~~stays 8~~ is 9 since 2026-12-09 (F6; `JOHANNA_PHASE3_IMPLEMENTATION.md` §6.15).
> - **Unchanged:**
>   - production `COST_TERMS` is empty, and the production journal is at v6 (v7 staged);
>   - execution is DISABLED and the scheduler is OFF;
>   - D15 is pending, so Phase 7 as a whole is not accepted;
>   - D16 is accepted as a pathway only;
>   - there was no MT5, provider, deployment or Git action.
> - The running backend (started 2026-12-06 21:13 UTC) predates these changes.

> **Phase 3 status correction (DD-34, recorded 2026-12-04 during R-Phase 4/5): Phase 3 was formally ACCEPTED by the user on 4 December 2026.** Statements below that Phase 3 is "not accepted", "unaccepted" or "awaiting user acceptance" are the historical record from before that decision and are kept unchanged. Accepted limitations carried forward: `ERR_NO_BUFFER_SPACE` (Windows) is not permanently resolved; Phase 4 does not compare the analysis's own symbol and timeframe with the requested ones (later hardening); production `COST_TERMS` is empty, so live proposals stay UNVERIFIED; strategies 2–4 use provisional, unvalidated parameters; execution DISABLED and scheduler OFF. The Phase 3 implementation is not reopened. R-Phase 4/5 status: `docs/R_PHASE_4_5_IMPLEMENTATION_REPORT.md` (implemented; not accepted).

> **Update 2026-12-04 (Phase 3 closure cycle, decisions K1–K13):**
> - **Phase 3 status: IMPLEMENTED — AWAITING INDEPENDENT REVIEW AND USER ACCEPTANCE.** Not accepted, not deployed (the running backend does not load these changes).
> - **Coordinator v2** (D-ORCH-1, Policy A): a contract violation, an evaluation error, or an unrecognised, missing or malformed explanation gives `EVALUATION_INCOMPLETE` and blocks every preference. Recognised input unavailability (an explicit allowlist, including TC's R5 check ids) does not. Phase 4 independently rescans every result and refuses (`evaluation_integrity`). History is not rewritten (v1 records keep version 1).
> - **NT-C:** Phase 4 refuses construction for every strategy when the trusted directional bias is `undetermined` or `conflicting` (`market_ambiguity`). It fails closed on missing data. TC-only refusals (R5, the V2 veto) do not block strategies 2–4.
> - **Days 9–10 decided by you (2026-12-04):**
>   - the sweep stop reference is `sweep_extreme` (LS1 kept; owner: you);
>   - the stop buffer is 0.25 × ATR14, a provisional baseline;
>   - gross 1:2 plus a mandatory net 1:2, with net unverified while `COST_TERMS` is empty;
>   - stop references confirmed; clearance limitation kept; parameters `PROVISIONAL_UNVALIDATED`;
>   - Day 10 scope is structural, causal and executable-price correctness only;
>   - D-BR-1 is documented and shown unreachable through trusted T4.
> - **Phase 4 wording:** strategy-specific for strategies 2–4 (presentation only).
> - **Full-regression gate:** gate2 met Day 16 AC2 on both Pythons (2026-12-04; 4,397 passed, 1 skipped each). **Gate3** (the final regression after the closure cycle) **stopped at its first failure on 3.13.3**: 1 failed, 1,168 passed; 3.11.8 was not run. Two older tests build partial suites by hand and now get `EVALUATION_INCOMPLETE` under the decided coordinator v2. That is a test-expectation conflict, not a product defect. With your authorisation the two expectations were corrected, and **gate4 then passed on both Pythons** (4,532 passed, 1 skipped, exit 0 each; zero `ERR_NO_BUFFER_SPACE`). **Day 16 AC2 is MET for the post-closure tree** (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §6.8–§6.9). `ERR_NO_BUFFER_SPACE` is **not** permanently resolved (residual risk).
> - **Final integrity correction (2026-12-04, after the independent source review):** the coordinator classified `qualified`, `not_qualified` and `not_applicable` results as evaluated before inspecting their reason codes, so a forged or hand-built result could hide a defect code. It now checks `contract_violation`, `…evaluation_error` and off-vocabulary codes first, for every status. Phase 4 inherits the fix through its own scan, and `risk_engine.py` is unchanged. **Gate5 passed on both Pythons** (4,661 passed, 1 skipped, exit 0 each). Phase 3 remains unaccepted, pending your final review (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §6.10).
> - **Exact reason-vocabulary correction (2026-12-04, after the gate5 read-only review):** prefix-only checking accepted invented in-prefix codes (for example `br_unknown_reason`). Each strategy's reason codes are now checked against an exact set of the identifiers the implementation emits: module literals, the interface's `<prefix>evaluation_error` / `<prefix>htf_unavailable`, and TC's eight T6 ids. A `qualified` result carrying any reason code is a defect. Phase 4 inherits this through its own scan, and `risk_engine.py` is unchanged. **Gate6 passed on both Pythons** (4,869 passed, 1 skipped, exit 0 each). **Status:** implemented and regression-passed; the independent review and your acceptance are outstanding. Phase 3 is **not** accepted (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §4.4, §6.11).
> - **Gate7: E1 coordinator integrity correction (2026-12-04, after the final independent review):** a BR, RR or LS `not_qualified` / `not_applicable` result with no reason code (which the interface never passes on, but a forged suite could) was classed `evaluated`, so a proposal could be built beside it. It is now a defect (`EVALUATION_INCOMPLETE`; Phase 4 refuses through its own scan). Trend continuation's legitimate no-code results are unchanged; `risk_engine.py`, strategies, versions and the allowlist are unchanged. **Gate7 passed on both Pythons** (4,940 passed, 1 skipped, exit 0 each). **Status:** implemented and regression-passed; independent review of the correction and your acceptance are outstanding. Phase 3 is **not** accepted (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §3.6, §4.5, §6.12).
> - **Gate8: full strategy-result integrity (2026-12-04, K1 as clarified by you):** Phase 4's independent scan now checks every strategy result against the full shared strategy-result contract, not only `setup_status` and `reason_codes`. That covers identity (including the suite key), versions, invalidation state, applicability and the candidate with its content id. Any contradiction refuses every strategy (`evaluation_integrity`). Phase 4 also refuses a qualified trend-continuation suite result that contradicts the T6 opportunity. The coordinator applies the same check when it is passed in. New genuine end-to-end tests take breakout, range and sweep each from the real strategy module through the interface, suite and coordinator to a Phase 4 proposal. Their strategy context is a supplied, labelled synthetic one. Strategies, versions, parameters, the allowlist, coordinator v2 / classification v1, costs and R:R policy are unchanged. **Gate8 passed on both Pythons** (5,368 passed, 1 skipped, exit 0 each). **Status:** implemented and regression-passed; independent review and your acceptance are outstanding. Phase 3 is **not** accepted (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §3.6, §4.6, §6.13).
> - **Gate9: market-analysis binding (2026-12-04, K1 as further clarified by you):** Phase 4 now refuses every strategy when any result's symbol, timeframe, `as_of_utc` or context id differs from the analysis it is evaluated in. This closes F1 of the Gate8 independent review. The binding implementation has been **independently reviewed** (read-only; no code defect found). **Focused regression passed on both Pythons** (3,659 passed, 1 skipped, exit 0 each). **Gate9 full regression passed on both Pythons** (5,691 passed, 1 skipped, exit 0 each). Documentation closure complete. Later hardening (not part of this fix): Phase 4 does not compare the analysis's own symbol and timeframe with the requested ones. **Phase 3 remains NOT ACCEPTED** (`docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §3.6, §4.7, §6.14).
> - **Unchanged:** the strategies and their versions, the risk-policy values, `COST_TERMS` (empty) and the frozen contract v1. Execution DISABLED; scheduler OFF.

> **Update 2026-12-03 (Phase 3, integrated four-strategy engine; roadmap 8–23 Dec):** *(superseded by the update above where they differ)*
> - **Status:** IMPLEMENTED (source) and TESTED (offline). **Not accepted** and not deployed. Days 9–10 were BLOCKED on Tracker STRAT.
> - **Full-regression gate (2026-12-03):** NOT MET at the time. Python 3.11.8 passed. Python 3.13.3 failed in three complete runs (2, 1 and 1 headless-browser failures; environmental causes, no code defect found).
> - **Where the record is:** `docs/JOHANNA_PHASE3_IMPLEMENTATION.md` (acceptance matrix §2, verification §6) and `docs/JOHANNA_PHASE3_DAY1_INDEPENDENT_REVIEW.md`. Phase 2 was accepted and contract v1 frozen (`docs/JOHANNA_PHASE2_DAY8_ACCEPTANCE.md` §8).
> - **Unchanged:** execution DISABLED; shadow scheduler not enabled by this work.
> - **Section dates:** the sections below keep their own last-updated dates.

> **Status vocabulary used throughout.** Every item is labelled with exactly one of the following. A higher status never implies a lower one was skipped, and a lower status never implies a higher one.
>
> | Label | Meaning |
> |---|---|
> | **PROPOSED** | Future work; not approved, not built |
> | **APPROVED — NOT IMPLEMENTED** | The user has approved the work; no code exists yet |
> | **IMPLEMENTED (source)** | The code exists in the working tree |
> | **TESTED (offline)** | Verified by automated tests on synthetic data |
> | **REGISTERED (source)** | A schema migration is registered in code but not applied to production |
> | **MIGRATED (production)** | Applied to the production journal, with evidence |
> | **DEPLOYED** | The running backend serves this code (after a user-controlled restart) |
> | **OPERATIONAL / ACTIVE** | Running in production |
> | **INACTIVE / DISABLED** | Present but deliberately not running |

---

## Contents

1. [Project overview and objectives](#1-project-overview-and-objectives)
2. [Current production state at a glance](#2-current-production-state-at-a-glance)
3. [System architecture](#3-system-architecture)
4. [T0–T6 analysis pipeline](#4-t0t6-analysis-pipeline)
5. [R1–R7 decision gates](#5-r1r7-decision-gates)
6. [Trend-continuation checklist and V1/V2 vetoes](#6-trend-continuation-checklist-tc1tc6-and-v1v2-vetoes)
7. [Account and broker intelligence (Phase 3)](#7-account-and-broker-intelligence-phase-3)
8. [Phase 4 risk construction and risk policy](#8-phase-4-risk-construction-and-risk-policy)
9. [P5 journal and audit infrastructure](#9-p5-journal-and-audit-infrastructure)
10. [P6 shadow evaluation infrastructure](#10-p6-shadow-evaluation-infrastructure)
11. [Cost-policy infrastructure](#11-cost-policy-infrastructure)
12. [Monitoring, reconciliation and notifications](#12-monitoring-reconciliation-and-notifications)
13. [Journal schema history and the v6 production migration](#13-journal-schema-history-and-the-v6-production-migration)
14. [Production opportunity investigation findings](#14-production-opportunity-investigation-findings)
15. [P6.2b.7 consistency investigation and P6.2b.8 shared structural-target contract](#15-p62b7-consistency-investigation-and-p62b8-shared-structural-target-contract)
16. [Frontend and control centre (B7)](#16-frontend-and-control-centre-b7)
17. [Future development roadmap (overview)](#17-future-development-roadmap-overview)
18. [The four trading strategies](#18-the-four-trading-strategies)
19. [Historical backtesting and validation](#19-historical-backtesting-and-validation)
20. [ML meta-model improvements](#20-ml-meta-model-improvements)
21. [Economic news and contextual analysis](#21-economic-news-and-contextual-analysis)
22. [Multi-pair and multi-timeframe scanning](#22-multi-pair-and-multi-timeframe-scanning)
23. [Development and operational principles](#23-development-and-operational-principles)
24. [Outstanding issues and known limitations](#24-outstanding-issues-and-known-limitations)
25. [Document maintenance](#25-document-maintenance)
26. [Long-term vision](#26-long-term-vision)
27. [Phase history and sources](#27-phase-history-and-sources)

---

## 1. Project overview and objectives

Johanna is a personal forex decision-support system for an Exness MetaTrader 5 cent account. It covers three instruments, **EURUSDc, GBPUSDc and USDJPYc** (requested as EURUSD, GBPUSD, USDJPY), on three timeframes, **H1, H4 and D1**.

**Purpose:** to watch the market, analyse it with transparent and deterministic rules, and say clearly either "no trade is justified, because …" or "this is a qualified candidate". A qualified candidate is then turned into fully risk-checked, *proposed* trade parameters for a human to review and, if they choose, execute **manually**.

**Objectives:**
1. Live market monitoring from MT5 (read-only).
2. Transparent technical analysis: indicators, market structure and market conditions.
3. Systematic strategy detection with explicit pass, fail and veto reasons.
4. Account-aware risk management and position sizing against real broker constraints.
5. A tamper-evident decision journal and audit trail.
6. Forward (shadow) evaluation of decision quality without trading.
7. Over time: multiple strategies, historical validation, ML-assisted ranking, contextual news analysis and multi-market scanning (all **PROPOSED**, §17–§22).

**What Johanna is not:**
- an automated trading robot;
- a source of guaranteed profit.

Johanna never places, modifies or closes orders (§2).

---

## 2. Current production state at a glance

### 2.1 State dimensions (2026-11-20; Phase 1 rows updated 2026-11-27)

> **Phase 1 update (2026-11-27).** These rows supersede the corresponding rows below where they differ.
>
> | Dimension | State | Evidence |
> |---|---|---|
> | **Latest source state** | Roadmap Phase 1 Days 1–6 on top of the four-strategy suite (2026-11-21/22). Additions: shared strategy interface and registry, typed candidate, content identifiers, read-only shared context with integrity check, per-strategy decision records, central autonomy policy (`autonomy.py`), trend continuation behind the interface (`trend_continuation@v2`), activation policy (`activation.py`) with persisted T4/TC6 evidence (`activation_evidence.py`) | working tree; Day 1–6 reports in `JohannaResearch/audits/` |
> | **Running backend** | PID 9616, `python -m johanna`, started **2026-11-24 12:58:21 UTC** by the user. It predates every Phase 1 Day 2–6 change, so **none of Phase 1 is deployed** | process start time vs file times (2026-11-27) |
> | **Latest validated state** | Day 6 final verification: full suites 3461 passed, 0 failed, 1 skipped (POSIX chmod) on Python 3.13.3 and 3.11.8. The browser-harness page-load intermittent occurred in one earlier 3.11 run and is undiagnosed. Day 7 results are in the Phase 1 acceptance report | Day 6 report; Day 6 final verification |
> | **Execution** | **DISABLED**, hard-set in `autonomy.EXECUTION_POLICY_STATE`; no enabling state exists. Enforced at the execution boundary, composition root and configuration. Status and readiness report the policy (in source; the running backend still reports the pre-Day-4 hard-coded values) | `autonomy.py`; `tests/test_autonomy_policy.py` |
> | **Strategy state** | Four strategies IMPLEMENTED (source), TESTED (synthetic), all behind one interface. Trend continuation is the deployed T6 setup (decision v2). Strategies 2–4 run on provisional, unvalidated parameters and are not deployed. **No strategy is empirically validated** | `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` |
> | **Source control** | Latest commit `5931cb1` (four-strategy suite and related work). Phase 1 Day 2–6 changes are **uncommitted**; Git only on request | session repository context (no Git command run) |

| Dimension | State | Evidence |
|---|---|---|
| **Latest source state** | P6 … P6.2b.8 (structural-target contract, decision v2), B7.2 frontend, P6.2b.9 (`request_queue_size = 64`), P6.2b.10 (test-only clock pinning), today's non-gating `strategy_diagnostics` and the offline replay framework (`johanna.replay`) | working tree |
| **Running backend** | PID 8436, `python -m johanna`, started **2026-11-20 08:21:03 UTC** by the user from their own `cmd.exe` window. It loaded the source as of that time: decision v2, B7.2, backlog 64. **It does not include today's `strategy_diagnostics`** (written after 08:21) | process start time vs file times; a production envelope at 08:29 carrying the v2-only `opposing_level_check` |
| **Latest validated state** | See `docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md`. All functional suites pass in every run (24 full-suite runs on 2026-11-20). The 3-consecutive-clean criterion was met on Python 3.13 at the end of the day (final code) but **not on Python 3.11**, because of Windows/Edge browser page-load intermittents (`ERR_NO_BUFFER_SPACE` family). They occur in parallel and sequential runs; no application defect was found | P6.2b.9, P6.2b.10 and closeout reports |
| **Production journal schema** | **v6** (migrated 2026-11-19, P6.2b.6b). Source registers v1–v6 only, so a restart triggers no migration | `journal_store.MIGRATIONS`; P6.2b.6b report |
| **Shadow scheduler** | **OFF**, last set by the user 2026-11-18 07:11 UTC. Not re-read today (the flag is in the journal); not changed by any work | P6.1 report |
| **Monitoring / reconciliation** | Implemented; **not active**. `broker_monitoring.status()` reports `enabled: false`; activation not authorised | source; `/status` |
| **Notifications** | Local inbox infrastructure only; **not active**; no external delivery | source |
| **Automatic backups** | **Disabled** (no schedule). Pre-migration backups happen only during migrations | runbook |
| **Execution** | Manual only. `autonomous_execution_active: false`; broker execution service disabled | `/status` (2026-11-20) |
| **Strategy state** | Trend continuation: IMPLEMENTED, TESTED, DEPLOYED (decision v2); parameters **experimental, not validated**; non-gating diagnostics IMPLEMENTED (source), not deployed. Breakout-retest, range reversal and liquidity sweep: specified; executable implementation **BLOCKED** (no approved parameters) | `JOHANNA_FOUR_STRATEGY_SPECIFICATION.md` §J |
| **L-P3 (2026-12-03)** | **Resolved (technical review).** The independent review of `range_reversal@v3` accepted all conditions on 2026-12-03; the risk register records a completed review and the feature-freeze gate's harness criterion is PERMITTED. The feature freeze itself is not declared (Phase 2 Day 8). *(Later: declared on 2026-12-03, contract v1 FROZEN; see the Phase 2 Day 8 row.)* **Correction (2026-12-03 10:46 UTC):** the backend started 2026-12-02 17:41:36 UTC (v2) is no longer running. The backend started by the user at 2026-12-03 08:22:19 UTC (PID 35416) most likely loaded v3, inferred from file times (`strategy_range.py` modified 07:17:48 UTC). v2 and v3 decision records may both exist (not inspected). Synthetic tests only; no empirical validation. The "Strategy state" row above predates the 2026-11-21 implementation of strategies 2–4 and is not updated by this entry | `docs/phase2-multi-timeframe-interface-design.md` §18.12–§18.15; outstanding work register row 31 |
| **M15 (2026-12-03)** | **IMPLEMENTED (source), TESTED (synthetic); accepted at source level (independent review, as reported by the user); not deployed, not validated.** M15 is a T6 analysis timeframe; all four strategies and the coordinator run unchanged on it; H4 is shown beside it as context only (`htf_context`, never used by decisions, strategies or risk). Risk: M15 proposals expire at the next M15 close; with production cost terms none can be approved (no M15 holding assumption). M5/M1 deferred. Shadow, notifications, cost evidence, replay stay H1/H4/D1 | `docs/JOHANNA_M15_IMPLEMENTATION.md`; `tests/test_m15.py` |
| **Phase 2 Day 8 (2026-12-03)** | **Update 2026-12-03 (approved finalisation): Phase 2 ACCEPTED (Days 7 and 8); feature contract v1 FROZEN.** Final verification passed on both interpreters (gate 345/345 PERMITTED, 1,976/1,976 targeted, ruff clean). D-C2 done (comment-only), L-P1 `mitigated` and resolved by contract, H4 Option B approved but not implemented (§8). *Original Day 8 entry:* Feature contract v1 PREPARED; harness criterion PERMITTED (3.13.3 and 3.11.8); user acceptance PENDING; feature freeze NOT DECLARED. L-P1 investigated: no integrity risk (availability only), no code change, register status `mitigated`, resolution by contract proposed. L-P2 and L-P4 remain (documented); L-P3 resolved. H4 role: option B recommended, pending approval, not implemented. Harness extended to M15 (test-only) | `docs/JOHANNA_PHASE2_DAY8_ACCEPTANCE.md`; register rows 33-36 |
| **Phase 3 Day 1 (2026-12-03)** | **IMPLEMENTED (source), TESTED (synthetic); awaiting independent review (not accepted); not deployed.** The orchestrator evaluates all four strategies independently on the shared context: each strategy is evaluated exactly once, with its own copy of the T6 result, inside its own failure boundary (an exception becomes that strategy's `not_evaluable`, `<prefix>evaluation_error`; the other three continue). The context is verified after each strategy. Coordinator unchanged (no voting, no priority). *Historical note (added 2026-12-04): "Coordinator unchanged" was accurate on 2026-12-03, the date of this entry. It has since been superseded by coordinator v2 (Phase 3 closure cycle, K1/D-ORCH-1: `EVALUATION_INCOMPLETE`), and by the final integrity correction of 2026-12-04 (defect codes inspected before the status); see the banner above and `docs/JOHANNA_PHASE3_IMPLEMENTATION.md` §3.6 and §6.10* | `docs/JOHANNA_PHASE3_DAY1_ORCHESTRATION.md`; `tests/test_orchestration.py` |
| **Approved policy** | 0.5% per trade; 2% daily on min(balance, equity); net 1:2; fresh equity; verified costs; structural target; manual execution | `RiskPolicy` (unchanged) |
| **Proposed / unapproved** | All `DecisionParameters` values (experimental); every improvement-register gate; strategies 2–4 parameters; cost evidence | registers |

### 2.2 At a glance

| Area | State | Label |
|---|---|---|
| Backend | Runs locally (`127.0.0.1:8765`); started and stopped by the user. Last restart: 2026-11-20 08:21:03 UTC (user) | OPERATIONAL |
| MT5 connection | **Read-only** (quotes, bars, account, symbols, positions, history). No order functions are used | OPERATIONAL (read-only) |
| Production journal schema | **v6 installed** (2026-11-19, P6.2b.6b) | MIGRATED (production) |
| Shadow scheduler | **OFF** since 2026-11-18 07:11 UTC (user) | INACTIVE |
| Monitoring and reconciliation | Implemented, **not active** | INACTIVE |
| Notifications | Local inbox infrastructure only; **not active**; no external delivery | INACTIVE |
| Automatic backups | **Disabled** | DISABLED |
| Production `CostTerms` | **Empty**: no verified commission, slippage or holding assumption. Every proposal's net reward:risk is UNVERIFIED and no proposal can be approved | EMPTY (by design until evidence is approved) |
| Autonomous execution | **Disabled by design**; manual execution only | DISABLED |
| Unattended operation | **Not permitted** (readiness reports blocking reasons) | NOT PERMITTED |
| P6.2b.8 shared structural-target contract | Implemented, tested and **deployed** (running since 2026-11-20 08:21 UTC); **formal user acceptance pending** (§15) | DEPLOYED |
| B7.2 frontend shell | Implemented, tested, **deployed** with the same restart; `docs/B72_IMPLEMENTATION_REPORT.md` placeholders still unfilled (§16) | DEPLOYED |
| P6.2b.9 backlog (`request_queue_size = 64`) | Implemented, tested, **deployed** with the same restart; user approval of the P6.2b.9 report not recorded | DEPLOYED |
| Trend-continuation diagnostics (`strategy_diagnostics`) | Implemented and tested in source; **not deployed** (restart checklist: deployment report §9.3) | IMPLEMENTED (source), TESTED |
| Historical replay framework (`johanna.replay`) | Implemented and tested on **synthetic data only**; offline (not served by the backend); real-data replay (TC-I2) awaits archive-access approval; no strategy performance validated | IMPLEMENTED (source), TESTED (offline) |

**Source control:**
- The working tree is on branch `phase-2.1-live-market-analysis`.
- The latest commit is `fdf662e` ("P6 shadow evaluation, cost evidence, schema v5/v6, operations, B7.2 frontend, P6.2b.8 target contract"), pushed at the user's request on 2026-11-19.
- Changes since that commit (P6.2b.9, P6.2b.10, today's diagnostics and documents) are **uncommitted**. Committing is done only when the user asks.

---

## 3. System architecture

**Layers and modules** (`src/johanna/`):

| Layer | Modules | Responsibility |
|---|---|---|
| Broker adapter | `adapters/mt5.py` | Read-only MT5 access, server clock verification |
| Live market | `live_market.py` | Quotes, bars and snapshots on demand; LIVE / CACHED / STALE / UNAVAILABLE labels |
| Analysis (pure) | `analysis/` (`snapshot`, `closure`, `continuity`, `sessions`, `window`, `indicators`, `structure`, `volatility`, `engine`, `features`, `conditions`, `setups`, `decision`, `recency`, `targets`) | Deterministic T1–T6 pipeline. No clock, no I/O, no broker imports (test-enforced) |
| Market analysis service | `market_analysis.py` | Runs the pipeline on a fresh snapshot and returns the analysis envelope |
| Strategies (pure) | `analysis/strategy_interface.py` (registry, contract, candidate, identifiers), `strategy_contract.py`, `strategy_context.py` (shared read-only context, `context_id`, `context_integrity`), `strategy_records.py` (per-strategy decision records), `strategies.py` (the suite), `strategy_trend.py`, `strategy_breakout.py`, `strategy_range.py`, `strategy_sweep.py`, `strategy_params.py` | Four independent strategies on one shared context; contract completion and validation, failing closed. Phase 1 additions (Days 2–5) are in source, not deployed. See `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` §12 |
| Coordination | `strategy_coordination.py` | Reads the four results (never changes them): agreement, conflict (no preference), duplicates, overlap, deterministic ranking. No voting, no strategy priority |
| Autonomy policy | `autonomy.py` (Day 4) | Single source of truth for execution permission. Hard-set DISABLED; used by `domain/execution.py`, `application.py`, `config.py`, `operations.py` |
| Activation | `activation.py`, `activation_evidence.py` (Day 6) | Persisted, sealed T4/TC6 evidence; per-evaluation activation eligibility. It gates nothing and never grants execution |
| Account intelligence | `account_intelligence.py` | Account, instruments, exposure, money conversion |
| Risk | `risk_engine.py` (pure), `risk_service.py` | Phase 4 construction, validation, sizing and the cost gate |
| Costs | `cost_evidence.py`, `cost_policy.py` | Structured cost evidence and broker-terms fingerprints |
| Cost research (inert) | `costs/` (`models`, `validation`, `spread`, `commission`, `swap`, `slippage`, `conversion`, `calculator`, `repository`, `reporting`, `research`) | Research-only transaction-cost evidence and calculator (2026-11-21). Not imported by trading, risk, the application or replay (test-enforced); no real evidence loaded. See `docs/JOHANNA_TRANSACTION_COST_EVIDENCE_MODULE.md` |
| Journal | `journal_store.py`, `decision_journal.py`, `trade_logbook.py`, `trade_links.py`, `evidence.py`, `backups.py` | SQLite journal (**not encrypted**) with a separate HMAC key and a tamper-evident audit chain; decisions, risk assessments, trade logbook, backups |
| Shadow | `shadow_evaluation.py`, `shadow_intents.py` | Scheduled closed-candle evaluation and shadow trade intents (research only) |
| Operations | `operations.py`, `broker_monitoring.py`, `reconciliation.py`, `notifications.py` | Readiness, monitoring, reconciliation and the notification inbox (inactive) |
| Application and API | `application.py`, `api.py` | Lifecycle, read-only JSON API, static assets |
| Frontend | `web/index.html`, `web/app.js`, `web/modules/*.js`, `web/styles.css` | Native ES-module dashboard (B7.2 architecture) |

**Principles built into the architecture:**
- **Purity:** analysis and risk computation are pure and deterministic. All I/O sits at the edges.
- **Read-only:** MT5 is never written to. No order code path exists.
- **Fail-closed:** any missing, stale or unverifiable input produces `NO_TRADE`, `UNVERIFIED` or `REJECTED`, never an approval.
- **Separated decisions (Phase 1):** strategy qualification, activation eligibility, coordinator review, Phase 4 risk approval and execution permission are separate. None grants the next; only `autonomy.py` decides execution, and it always denies.

---

## 4. T0–T6 analysis pipeline

| Stage | What it does | Label |
|---|---|---|
| **T0** | Evidence study of Exness session and closure behaviour and historical gaps (`docs/evidence/t0-exness-sessions/`). It found no unexplained gaps in the *standard*-symbol H1 history studied. Cent symbols were not studied | Evidence only |
| **T1** | Bar data quality and closure labels: `tick_observed`, `clock_only`, `forming` | IMPLEMENTED, TESTED |
| **T2** | Coordinated market snapshot (661 required candles + 1), with a freshness requirement (≤ 5 s) | IMPLEMENTED, TESTED |
| **T3** | Session schedule and continuity: expected candles, closures and gap classification | IMPLEMENTED, TESTED |
| **T4** | Window validation (`validate_window`): accepted or rejected, with reason codes | IMPLEMENTED, TESTED |
| **T5** | Indicators and structure (`analyse_window`): EMA20/50/200, ATR14, RSI14, ADX14, swings, support/resistance levels, volatility regime | IMPLEMENTED, TESTED |
| **T6** | Market conditions (regime, bias, location, swing context, volatility) plus the trend-continuation setup and the R1–R7 decision table | IMPLEMENTED, TESTED, DEPLOYED (decision version 1). Version 2 (P6.2b.8) is in source only |

**Notes:**
- T6 parameters (`DecisionParameters`) are **experimental defaults, not tuned or validated** (§19).
- The live path evaluates the window **without peer symbols**. An unexplained missing candle is therefore classified `gap_unknown`, which rejects the whole window (T4) and gives R1 (§24, F4).
- The T6 design specification is `docs/t6-market-conditions-design.md` (revision 2.6).

---

## 5. R1–R7 decision gates

| Rule | Outcome | Meaning |
|---|---|---|
| **R1** | `NO_TRADE` | Provenance, data or window failure (rejected T4 window, invalid input, stale snapshot) |
| **R2** | `NO_TRADE` | Provisional or undetermined data (for example a `clock_only` last candle) |
| **R3** | `NO_TRADE` | Market state cannot be determined |
| **R4** | `NO_TRADE` | Conflicting directional evidence, or V2 swing-context conflict |
| **R5** | `NO_TRADE` | A required setup input is unavailable (including untrusted support/resistance) |
| **R6** | `MARKET_CONDITION` | Market understood; setup not qualified (lists failed checks and vetoes) |
| **R7** | `TRADE_CANDIDATE` | Trend continuation qualified: 6 of 6 checks passed, no veto |

**Key facts:**
- Every outcome is **non-actionable** (`actionable: false`). A candidate is not a trade.
- An R7 must still pass Phase 4 (§8) before parameters are proposed.

---

## 6. Trend-continuation checklist (TC1–TC6) and V1/V2 vetoes

**Checks:**
- **TC1 regime:** ADX ≥ 25 and |slope50| > 0.25 ATR.
- **TC2 bias:** all four bias votes agree.
- **TC3 long-term:** close and EMA50 on the trend side of EMA200 (EMA200 mandatory).
- **TC4 pullback:** within 0.25 ATR of EMA20 in the last 5 candles, all `tick_observed`.
- **TC5 resumption:** close beyond EMA20.
- **TC6 clearance:** the nearest qualifying (strength ≥ 2) opposing level is at least 1.0 ATR from the close.
  - **Deployed behaviour (decision v1):** TC6 *passes* when no qualifying opposing level exists.
  - **P6.2b.8 (source only, decision v2):** TC6 **fails** when no qualifying opposing level exists, and validates the level with the shared structural-target contract (§15).

**Vetoes:**
- **V1 EMA50 structure break:** a pullback candle closes beyond its own EMA50.
- **V2 swing-context conflict:** a complete opposite swing sequence.

**Cautions** (reported, never vetoing): high volatility, overbought or oversold momentum, extended trend strength.

**Strategy status:**
- Trend continuation is the **only implemented strategy**.
- Its parameters are experimental and have not been historically validated.
- It **requires improvement** (§18.1).

---

## 7. Account and broker intelligence (Phase 3)

**IMPLEMENTED, TESTED, DEPLOYED (read-only):**
- Account snapshot: balance, equity, margin, free margin, leverage, currency (USC), with freshness and unit-consistency checks.
- Instrument specifications: contract size, tick size and value, volume min/step/max, digits, swap rates and modes, rollover.
- Exposure: open positions and pending orders, today's deals, realised losses.
- Money conversion to USC, including non-USD profit currencies (USDJPYc).
- Broker server clock verified against live ticks; the trading day is the broker server's calendar day.
- Broker-terms fingerprints, used to detect changes in instrument terms (§11).

---

## 8. Phase 4 risk construction and risk policy

### 8.1 Current risk policy (unchanged; must not be weakened)

| Rule | Value |
|---|---|
| Per-trade risk | **0.5 % of current equity** |
| Daily risk limit | **2 %** of **min(balance, equity)**; floating profit never raises it |
| Minimum reward:risk | **1:2 net**, after commission, swap and slippage. Gross ≥ 1:2 is a prerequisite |
| Equity freshness | Fresh account data is required; stale data gives UNVERIFIED |
| Execution | **Manual only**. Proposals are "proposed trade parameters (not an order)" |
| Unknown costs | **Never treated as zero**. Any unestablished cost makes net reward:risk UNVERIFIED and blocks approval |

Strategy expansion (§18) must **not** weaken any of these safeguards.

### 8.2 Construction methodology

**IMPLEMENTED, TESTED, DEPLOYED (engine version 3). Version 4 is in source only (P6.2b.8).**
- **Entry:** market; BUY at the ask, SELL at the bid.
- **Stop-loss:** beyond the last confirmed swing (`L_last` / `H_last`) by 0.25 × ATR14, rounded away from the entry to the tick.
- **Take-profit:**
  - It is the near edge of TC6's selected structural level, rounded towards the entry.
  - **No level means rejection.**
  - From engine v4 (P6.2b.8, source only), Phase 4 also revalidates that level independently through the shared contract.
- **Checks, in order:**
  - stop direction and target direction;
  - gross reward:risk ≥ 2;
  - costs gate (net ≥ 2 with every cost established);
  - money per lot, computed two ways, plus the MT5 calculator;
  - volume rounded **down** to the step;
  - margin;
  - daily risk;
  - a final budget recheck.
- **Statuses:**
  - `APPROVED_FOR_MANUAL_REVIEW`: every check passed. This is not an instruction to trade.
  - `REJECTED`: a verified rule breach.
  - `UNVERIFIED`: a required input can't be established.
- **Phase 4 remains the final authority for trade construction.** T6 never guarantees a 1:2 net outcome.

---

## 9. P5 journal and audit infrastructure

**IMPLEMENTED, TESTED, DEPLOYED.**
- **Storage:** a SQLite decision journal (`trading_journal.sqlite3`; **the database is not encrypted**) plus a separate HMAC key file. The HMAC audit chain is tamper-evident, not tamper-proof (no external anchor). Integrity checks and fail-closed startup states include `corrupt_database`, `orphaned_key` and `restore_required` (see `docs/operations-runbook.md`).
- **Decisions:**
  - Analyses are recorded as decisions.
  - Identical analyses are deduplicated by fingerprint into **observations**.
  - Risk assessments are linked to their decision.
  - Dimensions are kept separate: analysis outcome, risk status, trade eligibility and execution status.
- **Trade logbook and links:** manual trade records linked to decisions (P5.1 and later).
- **Backups:**
  - A mandatory, verified **pre-migration backup pair** is created on every schema migration.
  - There are **no automatic periodic backups** (§2).
  - Restore is a documented manual procedure.
- **Persisted evidence gap:**
  - Decision evidence stores each check's `{id, result}` only.
  - TC6's `evidence_id` and selected level are **not** journaled (§24).

---

## 10. P6 shadow evaluation infrastructure

**IMPLEMENTED, TESTED, DEPLOYED; scheduler INACTIVE.**
- **What it does:**
  - It evaluates each closed candle (all pairs and timeframes), about 25 s after close on the broker clock.
  - It records evaluation cycles, gate outcomes, risk results and **shadow trade intents**. These are for research only, and are created only for verified approved proposals.
- **Deduplication:** windows are deduplicated by `symbol|timeframe|close|a{analysis}|d{decision}|r{risk}`.
- **Activation:** only by explicit user approval. The dashboard has **no** control for it (read-only since B7.2).
- **History:**
  - ON 17 Nov 22:07 → OFF 22:16 UTC.
  - ON 18 Nov 06:52 → OFF 07:11 UTC.
  - **OFF since then.**

---

## 11. Cost-policy infrastructure

**IMPLEMENTED, TESTED, DEPLOYED (P6.2b.1); production terms EMPTY.**
- **Structured cost evidence:** commission, slippage and holding assumptions per timeframe. Each component carries currency, unit, basis, source, VERIFIED/APPROVED status, approval time, a 30-day maximum age and a broker-terms fingerprint.
- **Swap:** live MT5 rates, an approved holding assumption, and broker rollover events. Credits are never counted in Johanna's favour.
- **Production `COST_TERMS` is empty.** All live proposals are therefore UNVERIFIED (net reward:risk unverified), and no proposal can be approved.
- **Populating cost terms** requires user-approved evidence. That is a separate, explicitly authorised step (§17).
- **Research cost module (2026-11-21):** `src/johanna/costs/` adds spread, commission, swap, slippage and conversion evidence with provenance and a fail-closed calculator, for research only. It is **inactive**: it changes neither `COST_TERMS` nor any risk or replay result. No real broker cost has been verified (`docs/JOHANNA_TRANSACTION_COST_EVIDENCE_MODULE.md`).

---

## 12. Monitoring, reconciliation and notifications

**IMPLEMENTED, TESTED (P6.2b.4 operational reliability work); INACTIVE in production.**
- **Broker monitoring and reconciliation:** compare broker positions and deals with the journal and trade logbook, and report discrepancies.
- **Notifications:** a local inbox only. Nothing is created or delivered automatically, and there is no external delivery channel.
- **Readiness** (`operations.py`):
  - It reports checks and unattended-operation blocking reasons, for example `scheduler_disabled`, `costs_unverified` and `execution_disabled`.
  - Unattended operation is **not permitted**.

---

## 13. Journal schema history and the v6 production migration

| Schema | Status |
|---|---|
| v5 | REGISTERED (Phase 2), MIGRATED to production (P6.2b.3) |
| v6 | REGISTERED and offline-verified (P6.2b.5); preflight read-only (P6.2b.6a, P6.2b.6a.1); **MIGRATED to production (P6.2b.6b)** |

**P6.2b.6b (2026-11-19):**
- The user restarted the backend at 10:34:48 UTC.
- A pre-migration backup pair (v5) was created during startup and verified: `integrity_check` ok, 0 foreign-key violations, audit chain valid.
- The final schema is **6** (`PRAGMA user_version` and the backend journal status).
- Report: `docs/P626B_PRODUCTION_MIGRATION_REPORT.md`.

P6.2b.8 requires **no** schema change.

---

## 14. Production opportunity investigation findings

**Sources:** `docs/P6_OPPORTUNITY_DETECTION_INVESTIGATION.md` (source investigation) and `docs/P6_PRODUCTION_OPPORTUNITY_AGGREGATE_REPORT.md` (P6.1, read-only aggregate). The P6.1 verdict was **CANDIDATES GENERATED — RISK CONSTRUCTION BLOCKED**.

**Decisions:**
- **53 decisions over 41 distinct candles** (4,529 observations).
- Rule split: R6 62.3 %, R4 18.9 %, R1 11.3 %, R7 3.8 % (2), R2 3.8 %, R3/R5 0.
- Sources: `analysis_request` 46, `scheduled_evaluation` 5, `risk_request` 2.
- Timeframes: H1 42, H4 11, D1 0.

**The two R7 candidates:**
- Both were **EURUSD H1, bearish (SELL)**, from request-time analysis, with 87 observations.
- **Both were rejected by Phase 4 with `construction/target_structure`**, a structural-target issue: TC6 passed without a qualifying opposing level, and Phase 4 requires that level for the take-profit.
- No gross reward:risk was recorded, and no cost check was reached.

**Upstream bottlenecks:**
- TC1 and TC2 failed together in 30 of 45 evaluated setups.
- TC4 (no pullback) failed in 12 of 14 directional setups.

**Scheduled shadow evaluation:**
- **6 cycles** (H1 only, two short activations), all completed.
- **0 candidates, 0 intents.**
- One cycle was R1 with `closed_history_gap, gap_unknown`.

**Anomalies:**
- Three T4 gate rows from 17 Nov 22:00 show FAIL with no reason (old code).
- One R1 provenance failure: missing `broker_symbol`.

---

## 15. P6.2b.7 consistency investigation and P6.2b.8 shared structural-target contract

### 15.1 P6.2b.7 (offline investigation) — COMPLETE

`docs/P627_OFFLINE_CANDIDATE_RISK_CONSISTENCY_REPORT.md`. Verdict: **DESIGN INCONSISTENCY CONFIRMED — SAFE RESOLUTION IDENTIFIED**.
- TC6 passed in three no-target cases, while Phase 4 rejects every one of them.
- The recommended fix was Option C: a shared structural-target contract.

### 15.2 P6.2b.8 — APPROVED; IMPLEMENTED; TESTED; DEPLOYED (2026-11-20); user acceptance pending


> **Update 2026-11-20.** The user restarted the backend at 08:21:03 UTC, so decision v2 and the contract are **deployed** (a production envelope from 08:29 carries the v2-only `opposing_level_check`). Follow-up validation: P6.2b.9 (browser backlog fix, `docs/P629_BACKLOG_CORRECTION_AND_FINAL_VALIDATION_REPORT.md`), P6.2b.10 (clock-deterministic risk tests, Windows socket investigation, `docs/P6210_WINDOWS_SOCKET_AND_CLOCK_TEST_VALIDATION_REPORT.md`) and the closeout (`docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md`). An independent re-review on 2026-11-20 found the contract, TC6 and Phase 4 usage consistent and fail-closed. Formal acceptance is the user's decision. The note below is the original 2026-11-19 text.
> **Accuracy note.** The task brief for this document described P6.2b.8 as "approved but implementation pending". At the time of writing, the implementation **already exists in the working tree** (uncommitted). It was carried out under the user's P6.2b.8 brief on 2026-11-19. Validation: the focused and regression runs passed (712 tests on each of Python 3.11 and 3.13). Full suite: Python 3.11 was clean 3 of 3; Python 3.13 was clean 1 of 3, with two browser timing intermittents in code this phase didn't touch (P628 report §8). P628 verdict: **PARTIAL — IMPLEMENTATION COMPLETE WITH UNRESOLVED FAILURES**. It has **not** been reviewed or accepted by the user, **not** committed and **not** deployed. Report: `docs/P628_SHARED_STRUCTURAL_TARGET_IMPLEMENTATION_REPORT.md`.

**What is implemented in source:**
- **Shared contract** `johanna.analysis.targets.validate_structural_target`:
  - pure, with no exceptions on malformed input;
  - stable codes: `structural_target_valid`, `no_structural_target`, `target_strength_below_minimum`, `target_wrong_side`, `invalid_target_evidence`, `invalid_direction`, `target_clearance_insufficient`.
- **TC6:** no qualifying opposing level now **fails**. `DECISION_VERSION` 2.
- **Phase 4:** independent revalidation. A malformed target is a structured REJECTED (it previously caused an unhandled `AttributeError` and HTTP 500). `RISK_ENGINE_VERSION` 4.
- **Unchanged:** all risk safeguards and thresholds. No reward:risk filtering was added to T6, and no alternative target methods were introduced.

**Still required before it is operational:**
- a decision on the two Python 3.13 browser intermittents;
- user review and acceptance;
- a commit, when the user asks;
- a user-controlled restart (deployment).

---

## 16. Frontend and control centre (B7)

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

| Phase | Scope | Label |
|---|---|---|
| B7.1 | Frontend coverage, UX and workflow audit (`docs/B71_*.md`) | COMPLETE (documentation) |
| B7.2 | Application shell, grouped navigation, Overview, native ES-module architecture, read-only scheduler display, System Control Centre, Positions and Evidence pages | IMPLEMENTED, TESTED (every full-suite run); **DEPLOYED** with the user's 2026-11-20 08:21 UTC restart; report placeholders unfilled |
| B7.3 | Market Analysis, Decisions & Risk, cost readiness | PROPOSED (roadmap) |
| B7.4 | Trade Journal | PROPOSED |
| B7.5 | Positions & Reconciliation, Notifications (read-only) | PROPOSED |
| B7.6 | Backups & recovery, Evidence, System Control Centre completion (needs new read-only backend APIs) | PROPOSED |
| B7.7 | Integration, accessibility, responsive design, regression | PROPOSED |

**Rules for the control centre roadmap:**
- It stays **read-only for operational capabilities**.
- No UI control may activate the scheduler, execution or any unattended service without separate approval.

The `docs/B72_IMPLEMENTATION_REPORT.md` placeholders are still unfilled (§24).

---

## 17. Future development roadmap (overview)

> **SUPERSEDED 2026-12-09.** The authoritative roadmap is [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The table below is the pre-December roadmap, kept unchanged as a historical record (§25: removed from current direction with the owner-authorised roadmap reassessment). Several rows are out of date (for example, strategies 2–4 are implemented and accepted with Phase 3; B7.3–B7.7 were replaced by the desktop transformation; execution is now a major workstream, roadmap §8.8).

### 17.1 Historical record: pre-December roadmap table

All items below are **PROPOSED** unless stated otherwise. They remain standing objectives until completed or explicitly removed with the user's approval (§25).

| # | Workstream | Depends on | Label |
|---|---|---|---|
| 1 | Complete and deploy P6.2b.8 | full validation, user review, restart | DEPLOYED 2026-11-20; user acceptance pending |
| 2 | TC6 / T4 observability: journal TC6 `evidence_id` and level, T4 reason codes | — | PROPOSED |
| 3 | Approved cost evidence for production `CostTerms` (commission, slippage bound, holding assumptions) | user-approved evidence | PROPOSED |
| 4 | Peer-aware T4 continuity (reduce `gap_unknown` R1); cent-symbol history depth (D1) | investigation | PROPOSED |
| 5 | Trend-continuation improvements (§18.1) | backtesting (§19) | PROPOSED (standing objective) |
| 6 | Breakout and retest strategy (§18.2) | common risk engine, backtesting | PROPOSED (standing objective) |
| 7 | Range reversal strategy (§18.3) | same | PROPOSED (standing objective) |
| 8 | Liquidity sweep and reversal strategy (§18.4) | same | PROPOSED (standing objective) |
| 9 | Historical backtesting and validation harness (§19) | — | PROPOSED |
| 10 | ML meta-model (§20) | backtest and forward evidence | PROPOSED |
| 11 | Economic news and contextual analysis (§21) | news source decision | PROPOSED |
| 12 | Multi-pair and multi-timeframe scanning (§22) | strategies, scheduler approval | PROPOSED |
| 13 | Frontend B7.3–B7.7 (§16) | B7.2 deployment | PROPOSED |
| 14 | Forward evaluation: shadow outcome tracking against backtests | scheduler activation approval | PROPOSED |
| 15 | Monitoring, reconciliation and notification activation | explicit approval | INACTIVE — activation PROPOSED |
| 16 | Automatic backup schedule | design and approval | PROPOSED |
| 17 | Controlled execution, demo account first, with per-trade confirmation and independent hard limits | only after forward evaluation | PROPOSED (long-term; not authorised) |

---

## 18. The four trading strategies

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

These four strategies are **standing future development objectives**, not optional suggestions.

**Requirements for every strategy:**
- independent **detection conditions**;
- independent **rejection conditions** (fail and veto reasons);
- its own **structural risk construction** (structural stop and structural target);
- **historical validation** (§19);
- **performance evaluation** (backtest and forward).

**Rules shared by all strategies:**
- All strategies must use the **common Phase 4 risk engine**, with the unchanged risk policy (§8.1).
- No strategy may introduce weaker risk rules or manufactured targets.

### 18.1 Trend continuation — IMPLEMENTED (T6); requires improvements

- It is the existing T6 setup (§6), with experimental, unvalidated parameters.
- **Improvements needed (PROPOSED):**
  - historical validation of the TC1–TC6 thresholds;
  - TC4 pullback sensitivity (12 of 14 directional setups failed it);
  - TC1/TC2 co-failure analysis;
  - target availability under the P6.2b.8 rule;
  - D1 coverage.
- Any parameter change needs offline validation and explicit approval.

> **Update 2026-11-21:** strategies 2–4 are IMPLEMENTED (source) and TESTED (synthetic), with a coordinated assessment and per-strategy Phase 4 construction, on provisional, unvalidated parameters. They are not deployed and not validated (`docs/JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md`). The 18.2–18.4 texts below describe the specification.

> **Update 2026-11-27 (roadmap Phase 1):** all four strategies sit behind one shared interface and registry. Each produces its own validated decision record from one read-only shared context. Trend continuation runs only through that interface, as `trend_continuation@v2`, with its behaviour pinned to the pre-integration baseline. Downstream integration of strategies 2–4 is partial: Phase 4 constructs them only when the coordinator authorises; shadow evaluation and the activation policy cover trend continuation only. IMPLEMENTED (source), TESTED (synthetic); not deployed; not empirically validated (`JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` §12).

### 18.2 Breakout and retest — PROPOSED

- **Detection:** a confirmed break of a qualifying structural level, followed by a retest that holds.
- **Rejections:** false breaks, no retest, or opposing structure too close.
- **Risk construction:** stop beyond the retest structure; target at the next structural level.
- Not implemented.

### 18.3 Range reversal — PROPOSED

- **Detection:** a confirmed range (low trend strength, bounded by qualifying support and resistance) with a rejection at a boundary.
- **Rejections:** trending regime, or the boundary already broken.
- **Risk construction:** stop beyond the boundary; target at the opposite boundary or the mid-range structure.
- Not implemented.

### 18.4 Liquidity sweep and reversal — PROPOSED

- **Detection:** price sweeps a prior swing extreme or a cluster of equal highs or lows, then closes back inside, with confirmation.
- **Rejections:** acceptance beyond the swept level, or no confirmation.
- **Risk construction:** stop beyond the sweep extreme; target at the opposing structure.
- Not implemented.

---

## 19. Historical backtesting and validation

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

**PROPOSED.**
- **Approach:**
  - A backtest harness that runs the **same** strategy and risk code over broker history.
  - It includes spread and the established cost model, with no lookahead (results unchanged when future bars are removed).
  - It must be reproducible from saved bar sets.
- **Reports:** trade count, win rate, expectancy, profit factor and maximum drawdown, per strategy, pair and timeframe.
- **Uses:**
  - validating the experimental T6 parameters;
  - measuring candidate frequency, the `target_structure` rate and the 1:2 achievability rate.
- **Required before:** parameter tuning, ML work or any execution discussion.

---

## 20. ML meta-model improvements

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

**PROPOSED (deferred until backtest and forward evidence exist).**
- **Role:** a meta-model that ranks or filters candidates already produced by the rule-based strategies, for example by estimating the probability of reaching the target before the stop.
- **Constraints:**
  - It may only **reduce** or **veto**.
  - It may never create candidates, raise size, or bypass any risk rule.
  - It must be trained and evaluated on out-of-sample data, with the journal and backtests as sources.

---

## 21. Economic news and contextual analysis

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

**PROPOSED.**
- **Event-risk filter:** high-impact calendar events near the entry block or flag a setup. A calendar adapter exists in source; no filter is implemented.
- **Contextual review:** an advisory review (for example Gemini, which needs a news source and licence decision plus an API key) attached to each setup: confirm, weaken or invalidate.
- **Constraints:**
  - AI output can never raise size or remove a risk veto.
  - The pipeline must run unchanged with AI disabled.
  - Prompts and responses are journaled.

---

## 22. Multi-pair and multi-timeframe scanning

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

**PROPOSED.**
- **Approach:**
  - Scan all configured pairs and timeframes, H1, H4 and D1 (and later more pairs), for all strategies.
  - Rank candidates.
  - Respect daily and open-exposure risk across simultaneous candidates.
- **Prerequisites:** the existing shadow scheduler covers closed-candle evaluation of 3 pairs × 3 timeframes for trend continuation, but is **INACTIVE**. Activation needs explicit approval.
- **Open data issues:** D1 history depth for cent symbols (§24).

---

## 23. Development and operational principles

1. **Fail closed.** Missing, stale or unverifiable input gives NO_TRADE, UNVERIFIED or REJECTED, never an approval.
2. **MT5 is read-only.** No order placement, modification or closing; execution is disabled by design.
3. **Risk safeguards are never relaxed** to increase frequency (§8.1). Unknown costs are never zero.
4. **Phase 4 is authoritative** for trade construction. A candidate is not a trade, and a proposal is not an order.
5. **Determinism and purity** in analysis and risk code, with no lookahead.
6. **The user controls the system:**
   - restarts, migrations, scheduler activation and cost evidence are user-controlled;
   - silence is never approval;
   - each phase stops for review.
7. **Production data is protected:**
   - no access to `data/`, the journal, keys, backups or WAL/SHM without explicit authorisation;
   - never expose account IDs, logins, tickets, position IDs, keys or HMAC values.
8. **Honest reporting:**
   - test failures and intermittents are reported, not hidden;
   - assertions are never weakened to pass.
9. **Phased delivery:** design, then offline implementation and tests, then a preflight, then a user-controlled deployment, then separately approved activation.
10. **Git only when asked.**

---

## 24. Outstanding issues and known limitations

| # | Issue | Severity | Status |
|---|---|---|---|
| 1 | TC6/Phase 4 structural-target inconsistency (2/2 production candidates lost) | HIGH | Fixed in source (P6.2b.8); not yet validated in full or deployed |
| 2 | Production `CostTerms` empty, so no approvable proposal | HIGH (by design) | Awaiting approved cost evidence |
| 3 | `gap_unknown` from peerless T4 continuity can block whole windows (R1) | MEDIUM | Open (F4) |
| 4 | Cent-symbol D1 history depth for 661 candles unverified; D1 has 0 production decisions | MEDIUM | Open (F5) |
| 5 | TC6 `evidence_id`/level and T4 reason codes not journaled | MEDIUM (audit) | **IMPLEMENTED (source), TESTED** 2026-11-26 (roadmap Day 6; `t4_evidence` / `tc6_evidence`); not deployed. Rows recorded before deployment have no such evidence |
| 6 | T6 parameters experimental and unvalidated | MEDIUM | Open (§19) |
| 7 | TC4 pullback and TC1/TC2 bottlenecks | INFO | Under analysis |
| 8 | Old-code T4 FAIL rows without a reason (17 Nov) | LOW | Historical anomaly |
| 9 | One R1 provenance failure (missing `broker_symbol`) | LOW | Open |
| 10 | No automatic backups | MEDIUM | Proposed |
| 11 | B7.2 deployed 2026-11-20; `docs/B72_IMPLEMENTATION_REPORT.md` placeholders unfilled | LOW | Pending |
| 12 | Intermittent browser test `test_browser_account::test_zero_values_are_distinct_from_unavailable` (timed out once; 5/5 in isolation) | LOW | Recorded; unexplained |
| 13 | P6.2b.8 and B7.2 committed and pushed in `fdf662e` (2026-11-19); P6.2b.9, P6.2b.10, diagnostics and documents since then uncommitted | INFO | Commit on user request |
| 14 | Windows/Edge `ERR_NO_BUFFER_SPACE` browser intermittents under parallel full-suite load (no application defect found) | MEDIUM (validation) | Open — decision in `docs/JOHANNA_OUTSTANDING_WORK_REGISTER.md` |
| 15 | Risk tests with deals timestamped from the real clock fail within 60 s after 00:00 UTC | LOW (test-only) | See the closeout reports |
| 16 | Journal list `state` reports `EXPIRED` from `as_of + timeframe`. `as_of_utc` is the open of the last closed candle, so a real decision is EXPIRED as soon as it is recorded (risk fixtures use the forming candle and hide this). The activation policy uses its own rule | MEDIUM (display/semantics) | Open; correction needs your decision (journal list, API, dashboard) |
| 17 | Activation requirements defined for trend continuation only; strategies 2–4 are blocked (`activation_requirements_undefined`) | INFO (deferred) | Phase 3 decision |
| 18 | The activation policy gates nothing (no consumer); downstream contract revalidation by coordinator and Phase 4 is also deferred | INFO (deferred) | Separate approval |
| 19 | Phase 1 Days 2–6 (interface, records, autonomy policy, activation) not deployed: the backend (PID 9616) predates them | INFO | User-controlled restart |
| 20 | Browser-harness page-load timeout (`.page-heading h1`) under full-suite load, e.g. `test_browser_chart_usability` on Python 3.11 (Day 6) | LOW (validation) | Open; undiagnosed (related to #12/#14) |
| 21 | Trend continuation `not_qualified` without reason codes when a check is unavailable or not applicable (`REASON_CODES_REQUIRED = False`) | LOW (audit) | Preserved deliberately; changing it is a T6 decision-semantics change |
| 22 | The execution-permission decision is not journalled | LOW (audit) | Open |

---

## 25. Document maintenance

1. This document **must be updated after every completed and reviewed development phase**.
2. **Approval alone does not mean implementation is complete.** Record APPROVED — NOT IMPLEMENTED until code exists.
3. **Implementation alone does not mean production deployment is complete.** Record IMPLEMENTED or TESTED until a user-controlled restart or migration is evidenced.
4. **Operational activation is recorded separately** from deployment. Examples: scheduler ON, monitoring active, cost terms populated.
5. **Historical statuses are updated only when supported by evidence**: a report, test output or verified production read.
6. **Future roadmap items remain visible** until completed or explicitly removed with user approval. This explicitly includes the four strategies (§18).
7. Each update records the date and the phase that caused it (§27).

---

## 26. Long-term vision

> **Roadmap superseded (2026-12-09).** The authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). The roadmap content of this section is kept as a historical record and is not current direction.

Johanna becomes a trustworthy, evidence-driven trading co-pilot:
- it continuously and transparently analyses the configured markets with **four validated strategies**: trend continuation, breakout and retest, range reversal, and liquidity sweep and reversal;
- every candidate passes through one **common, uncompromising risk engine** (0.5 % per trade, 2 % daily, net 1:2 minimum, verified costs);
- decisions are ranked with **historically validated** evidence and, later, an ML meta-model that can only make the system more conservative;
- news and context can only weaken or veto;
- everything is journaled with a tamper-evident audit trail, and decision quality is measured forward against backtests.

Any form of execution remains a distant, separately approved step: demo account first, explicit per-trade confirmation, independent hard limits and a kill switch. The human stays in control.

---

## 27. Phase history and sources

| Phase | Summary | Status |
|---|---|---|
| Week 1–2 / Phase 1 | Data foundation, lifecycle, acceptance | Complete (`docs/phase-1-acceptance-report.md`) |
| T0–T6, Phase 2.1 | Live market analysis pipeline and dashboard panels | Complete, committed |
| E1 | Market-data recency integrity (T4 recency) | Complete, committed |
| Phase 3 | Account intelligence | Complete, committed |
| Phase 4 | Risk construction | Complete, committed |
| P5.0 / P5.1 | Journal design and implementation | Complete, committed (`docs/phase-5-architecture.md`) |
| P6 / P6.2a / P6.2b.1 | Shadow evaluation, risk corrections, cost evidence | Implemented, deployed (committed in `fdf662e`) |
| Phase 2 (schema v5) / P6.2b.3 | v5 registration and production migration | Migrated |
| P6.2b.4 | Operational reliability and reconciliation | Implemented (inactive) |
| P6.2b.5 / 6a / 6a.1 / 6b | v6 registration, preflight, identity check, production migration | **v6 migrated 2026-11-19** |
| B7.1 / B7.2 | Frontend audit; shell and architecture | B7.1 complete; B7.2 implemented, deployed 2026-11-20 |
| P6 investigation / P6.1 | Opportunity detection (source and production aggregate) | Complete |
| P6.2b.7 | Offline candidate-to-risk consistency investigation | Complete |
| P6.2b.8 | Shared structural-target contract | Approved; implemented; tested; deployed 2026-11-20; acceptance pending |
| P6.2b.9 | Browser connection backlog (`request_queue_size = 64`) | Implemented; tested; deployed 2026-11-20 (PARTIAL report) |
| P6.2b.10 | Clock-deterministic risk tests; Windows socket investigation | Test-only; PARTIAL report |
| 2026-11-20 workday | Non-gating trend-continuation diagnostics; four-strategy spec §J; documentation accuracy | Implemented (source), tested; see closeout reports |
| 2026-11-20 end of day | Historical replay framework (synthetic validation); acceptance matrix; browser validation policy proposal | Implemented (source), tested offline; not run on real data |
| Roadmap Phase 1 (Days 1–7, 2026-11-25 to 2026-11-27) | Baseline inspection; shared strategy interface; decision records and context; autonomy policy; trend-continuation integration; activation checks and T4/TC6 evidence; Phase 1 acceptance review | Implemented (source), tested (synthetic); not deployed; uncommitted; acceptance pending (reports in `JohannaResearch/audits/`) |
| — | This status document created | 2026-11-19 |

**Status vocabulary: what is implemented vs. operational.** P6 through P6.2b.8 and B7.2 are committed (`fdf662e`); later work is uncommitted. "Deployed" means the running backend loaded that working-tree code at the last user restart (2026-11-20 08:21 UTC). It does not mean the code is committed, and a capability implemented in source is not a service that has been activated.
