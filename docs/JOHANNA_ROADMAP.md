# Johanna roadmap

**Status:** authoritative; accepted in principle by the owner on 2026-12-09 (RD-0), with the
decisions RD-1 to RD-16 incorporated (§23). This is the project's single source of truth for direction, scope,
sequencing, evaluation and acceptance. It was established on 2026-12-09 and supersedes the roadmap
overview in `JOHANNA_CURRENT_STATUS.md` §17 (kept there as history) and the other roadmap statements
listed in §22.

**Owner:** the project owner. Changes to scope, sequencing or gates need the owner's approval.

**Maintained with:**

- [`JOHANNA_CURRENT_STATUS.md`](JOHANNA_CURRENT_STATUS.md): detailed current state.
- [`JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md`](JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md):
  open-item ledger and acceptance evidence.
- [`JOHANNA_DESKTOP_PLATFORM.md`](JOHANNA_DESKTOP_PLATFORM.md): platform architecture and
  operation.

**What this document is:** a plan. It makes no completion-date commitments, and it does not
authorise any protected operation (§20).

---

## Contents

1. [Executive overview](#1-executive-overview)
2. [Original vision and current direction](#2-original-vision-and-current-direction)
3. [The enduring objective: an autonomous trading engine](#3-the-enduring-objective-an-autonomous-trading-engine)
4. [Two product pillars](#4-two-product-pillars)
5. [Verified current state](#5-verified-current-state)
6. [Historical phases and acceptance record](#6-historical-phases-and-acceptance-record)
7. [Target architecture](#7-target-architecture)
8. [Trading engine roadmap](#8-trading-engine-roadmap)
9. [Desktop platform roadmap](#9-desktop-platform-roadmap)
10. [Authentication and security](#10-authentication-and-security)
11. [Account configuration and risk preferences](#11-account-configuration-and-risk-preferences)
12. [Operating modes](#12-operating-modes)
13. [ML research](#13-ml-research)
14. [Gemini and the Johanna Assistant](#14-gemini-and-the-johanna-assistant)
15. [Implementation workstreams](#15-implementation-workstreams)
16. [Dependencies and critical paths](#16-dependencies-and-critical-paths)
17. [Comprehensive evaluation programme](#17-comprehensive-evaluation-programme)
18. [Formal acceptance gates](#18-formal-acceptance-gates)
19. [Deferred work](#19-deferred-work)
20. [Approval boundaries](#20-approval-boundaries)
21. [Definition of the intended final product](#21-definition-of-the-intended-final-product)
22. [Document traceability](#22-document-traceability)
23. [Decision register](#23-decision-register)

### Status vocabulary

These statuses are used everywhere in this document.

| Status | Meaning |
|---|---|
| **COMPLETED AND ACCEPTED** | Built, tested, and acceptance by the owner is recorded |
| **IMPLEMENTED — AWAITING ACCEPTANCE** | Built, tested and reviewed; the owner's acceptance is not yet recorded |
| **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** | Built and tested by the implementer only |
| **PARTIALLY IMPLEMENTED** | Some of the capability exists; named parts are missing or inactive |
| **IN PROGRESS** | Work under way |
| **AUTHORISED — NOT STARTED** | Approved scope with no implementation yet |
| **DEFERRED** | Agreed to wait for a named dependency |
| **BLOCKED** | Cannot proceed until an external dependency or decision is resolved |
| **REQUIRES SEPARATE APPROVAL** | Crosses a protected boundary (§20) |
| **MISSING** | Required for the target product; not built, not yet scheduled |

The roadmap also keeps these distinctions:

- Implemented is not deployed. "Deployed" means a running backend loaded the code.
- Deployed is not activated. "Activated" means an operational capability was switched on.
- No status here implies that a strategy is profitable.

---

## 1. Executive overview

**We are building an autonomous algorithmic forex trading engine, supported by a complete, secure
and intelligent desktop trading platform.**

### Where things stand on 2026-12-09

**The engine's analysis, strategy, ranking and risk logic is substantial and well tested.**

- Four strategy families are accepted: TC2, BR1, RR3 and LS1 (Phase 3, 2026-12-04).
- Opportunity ranking and decision intelligence are accepted (R-Phase 4/5, 2026-12-05).
- The deterministic Risk Engine is at version 9.

**The engine is not yet autonomous, and it cannot trade.**

- No order is ever sent: there is no `order_send`, and execution is hard-disabled.
- The decision cycle runs only on request.
- The production journal cannot store decision cycles: it is at v6, and v7 is staged.
- Production transaction costs are empty (D15 is blocked), so every live proposal stays cost
  UNVERIFIED.
- No strategy has demonstrated an edge on real historical data.

**The desktop platform was implemented on 2026-12-09 and needs independent review.**

- Real authentication with Administrator and Trader roles.
- A Trader and an Administrator workspace with all eleven feature areas.
- Manual, Assisted and Autonomous operating modes, with an emergency stop.
- Dynamic account configuration with USC/ZAR handling.
- Gemini Trading Intelligence and the Johanna Assistant, tested with mocks only.

### Next steps (§16)

There are two critical paths, and they must not be conflated:

- **Desktop platform path:** independent review and acceptance of the 2026-12-09 platform
  (Acceptance Gates A, B and D).
- **Autonomous engine path:**
  1. Close Phase 7: D15 evidence and approvals.
  2. Approve the v7 journal migration.
  3. Build scheduling, supervision and recovery.
  4. Build the execution engine, which is a major workstream.
  5. Validate empirically: M15 data, replay and the strategies.
  6. Pass the Dry-Run Readiness Gate (controlled, non-live; nothing is sent).
  7. Separately, the Live Execution Authorisation Gate (explicit recorded authorisation).

---

## 2. Original vision and current direction

### Original vision (2026-11)

A personal forex decision-support system for an Exness MetaTrader 5 Standard Cent account:

- three instruments (EURUSDc, GBPUSDc, USDJPYc) on H1, H4 and D1;
- read-only market data and deterministic analysis;
- a fail-closed Risk Engine;
- a long-term goal of controlled autonomous execution, preceded by forward evaluation.

The product direction review of 2026-11-11 (`product-direction-review.md`) found that the trading
logic did not yet exist. The phases since then built it.

### Current direction (2026-12)

The objective is unchanged: a capable, reliable and genuinely autonomous trading engine. Around it
there is now a complete desktop product.

**Product scope:**

- Manual, Assisted and Autonomous operating modes of one product.
- Secure multi-user access with Administrator and Trader roles.
- Dynamic broker and account configuration, with USC first and ZAR supported.
- Quantitative ML candidate-quality evaluation (research).
- Two Gemini capabilities: contextual Trading Intelligence and the conversational Johanna
  Assistant.
- Education, journaling, research and wellbeing features.

**Controls:**

- An independent evaluation programme and formal acceptance gates.
- A deliberate, separately authorised path to live trading.

### What changed in the plan, and why the old roadmap no longer fit

| Old roadmap position (status doc §17, 2026-11) | Reality on 2026-12-09 |
|---|---|
| Strategies 2–4 "PROPOSED, not implemented" | Implemented, and accepted with Phase 3 (provisional parameters) |
| Frontend B7.3–B7.7 as small read-only increments | Replaced by the authorised full desktop transformation (implemented 2026-12-09) |
| "Phase 6: ML and time-series validation", with Gemini an unresolved separate workstream | ML is still Phase 6 (deferred). Gemini is now implemented with mocks as a separate workstream (§14) |
| Execution as item 17: "long-term; not authorised" | Execution is a major engineering workstream with its own lifecycle, evaluation and gates (§8.8). Building it is distinct from activating it |
| No authentication, users or roles | A security workstream (§10), implemented |
| One account and currency assumed | Dynamic account configuration, with USC and ZAR (§11) |
| Evaluation by regression runs | A full independent evaluation programme (§17) and acceptance gates A–G (§18) |

---

## 3. The enduring objective: an autonomous trading engine

Johanna is complete only when the engine reliably does all of the following:

1. interprets market data correctly and fails closed on bad data;
2. **continuously understands the whole eligible instrument universe**: it analyses every
   configured, available and eligible instrument independently, coordinates opportunities
   across the portfolio, and fails closed per instrument (§8.10, RD-7). Selecting a pair is an
   inspection choice, never a restriction on what Johanna analyses;
3. identifies opportunities with explicit, reproducible rules;
4. evaluates evidence: strategies, ML quality and context, without generative override;
5. manages risk deterministically, with the Risk Engine authoritative;
6. executes authorised trades and verifies them;
7. manages open positions and pending orders;
8. reconciles its state with the broker;
9. recovers safely from disconnections, restarts and failures;
10. leaves a complete audit trail.

**Rule: completing the user interface is never the definition of completing Johanna.** The
platform makes the engine understandable and controllable; it does not replace it. A finished
desktop application with an unready engine is a finished platform, not a finished Johanna.

---

## 4. Two product pillars

| | Pillar A: Trading Engine (primary objective) | Pillar B: Desktop Platform (supporting product) |
|---|---|---|
| Purpose | Market interpretation, decisions, risk, execution, position management, recovery | Configure, monitor, understand and control the engine; manual trading support; education |
| Measure of success | Reliable, evidence-based decisions; correct risk; verified execution; safe recovery; credible empirical performance | Secure, accessible, complete, honest (never invents data) and usable |
| Main roadmap sections | §8, §11, §13, §14.1 | §9, §10, §12, §14.2 |
| Main gates | C, E, F, then G: the Dry-Run Readiness Gate and, separately, the Live Execution Authorisation Gate | A, B, D |

---

## 5. Verified current state

Verified on 2026-12-09 against the repository, the ledger and test evidence.

### 5.1 Engine capabilities

| # | Capability | Current state | Status |
|---|---|---|---|
| 1 | Market data acquisition and validation | Live MT5 read-only quotes and bars; T4 window validation; recency integrity; closure handling; H1/H4/D1 live pipeline | **COMPLETED AND ACCEPTED** (Phases 1, 2.1, E1). Historical M15 pipeline: **BLOCKED** (L10) |
| 2 | Multi-timeframe analysis | T0–T6 pipeline; higher-timeframe checks inside strategies | **COMPLETED AND ACCEPTED**. H4 Option B informational context: **DEFERRED** (approved as a future direction only) |
| 3 | Market structure and regime | Structure, volatility and market-state modules within T0–T6 | **COMPLETED AND ACCEPTED** within T0–T6. A dedicated regime model: **MISSING** (research) |
| 4 | Strategy generation | Shared strategy interface, registry and typed candidates | **COMPLETED AND ACCEPTED** (Phase 3) |
| 5 | TC2 / BR1 / RR3 / LS1 | Implemented behind one interface; coordinator v2 | **COMPLETED AND ACCEPTED** as engineering. Parameters `PROVISIONAL_UNVALIDATED`; **no empirical edge demonstrated** |
| 6 | Ranking and coordination | R-Phase 4 opportunity ranking; R-Phase 5 decision intelligence | **COMPLETED AND ACCEPTED** (2026-12-05). Decision cycle on request only (DD-05) |
| 7 | ML candidate quality | Specification only (2026-12-09) | **DEFERRED** (Phase 6, until Phase 7 is accepted) |
| 8 | Gemini Trading Intelligence | Shadow-only service, strict schema, audit; mocks only | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** (2026-12-09). Real calls: **REQUIRES SEPARATE APPROVAL** |
| 9 | Deterministic risk management | Phase 4 construction; `RISK_ENGINE_VERSION` 9 (F6); G9R-I1 analysis identity | Core **COMPLETED AND ACCEPTED**. F6 and G9R-I1: **IMPLEMENTED — AWAITING ACCEPTANCE** |
| 10 | Position sizing and portfolio exposure | Sizing never rounds up to the minimum volume; daily risk; Phase 7 cost and risk intelligence; correlation module | **PARTIALLY IMPLEMENTED**. Costs empty, so live proposals are UNVERIFIED; ZAR sizing fails closed |
| 11 | Broker integration and order execution | `ExecutionGateway` re-checks the Risk Engine; `DisabledExecutionService` refuses everything; **no `order_send`** | **MISSING**: a substantial capability gap, not a minor omission |
| 12 | Position and order lifecycle | Manual trade logbook (user-recorded, not broker-verified) | **MISSING** (automated lifecycle) |
| 13 | Open-position monitoring | Broker monitoring module (P6.2b.4), inactive | **PARTIALLY IMPLEMENTED** (inactive; activation needs approval) |
| 14 | Account-level risk monitoring | Account intelligence (Phase 3); account configuration reconciliation (2026-12-09) | **PARTIALLY IMPLEMENTED** |
| 15 | Broker reconciliation | Reconciliation module (P6.2b.4), inactive | **PARTIALLY IMPLEMENTED** (inactive) |
| 16 | Failure detection and recovery | Collector locks; no worker supervision or restart policy (B3) | **MISSING** |
| 17 | Auditability | Production journal v6; v7 staged (cycles not durable in production); auth, workspace and AI audits (2026-12-09) | **PARTIALLY IMPLEMENTED**. v7 migration: **REQUIRES SEPARATE APPROVAL** |
| 18 | Multi-instrument analysis and portfolio coordination (RD-7) | Cycle over 1–4 instruments with cross-instrument ranking and structural correlation (accepted); fixed three-instrument universe; sequential; cycle-level WAIT on any incomplete M15 member; no per-instrument status board or coverage metrics | **PARTIALLY IMPLEMENTED** (approved requirement; §8.10) |

### 5.2 Platform capabilities

| Area | Current state | Status |
|---|---|---|
| Internal restructure | Domains inside `src/johanna/`; backup in `..\Johanna-pre-transformation-backup-2026-12-09` | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** |
| Desktop shell | Edge app mode (`python -m johanna.desktop`), no new dependency | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** |
| Authentication and users | First-run setup, sessions, CSRF, RBAC, user management, audit | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW**. Argon2id: **REQUIRES SEPARATE APPROVAL** (dependency) |
| Trader and Admin workspaces, 11 feature areas | All pages on real backend data; unavailable data labelled | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** |
| Operating modes and emergency stop | Persistent, audited, backend-enforced; readiness check | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW**. Execution stays disabled in every mode |
| Account configuration (USC/ZAR) | Provenance, discrepancies, history, material-change rules | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW**. ZAR journal records blocked by a CHECK constraint |
| Gemini settings and Assistant | Switches, provider status, usage, audit; assistant chat | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** |

### 5.3 Regression evidence (two separate baselines, kept separate)

- **Before the restructure (Phase 7 closure, tree `1669a1dd…`):** 6,476 passed and 1 skipped on
  both 3.13.3 and 3.11.8. Evidence in `docs/evidence/phase7-closure-2026-12-09/`. This remains the
  accepted-phase evidence.
- **After the restructure and platform work (2026-12-09, uncommitted):** full runs on both
  interpreters and the browser suite are recorded in
  `JOHANNA_DESKTOP_TRANSFORMATION_REPORT_2026-12-09.md` §8–§9. This is new evidence for the new
  tree; it does not re-certify earlier phases.
- **Later changes on the same day (2026-12-09):** made after the first post-restructure runs:
  default-deny authorisation (RD-9), the scheduler
  activation lock (RD-12) and the instrument exclusion report (RD-11). A clean full regression
  of the final tree is recorded in the transformation report §8–§9. None of these changes is
  accepted; independent review is outstanding (RD-13).
- **Final regression of that tree (2026-12-09, 19:40–20:56, fingerprint `4b9f13d1…`, 421
  files):**
  - Python 3.13: 6,389 passed, 1 skipped.
  - Python 3.11: 6,389 passed, 1 skipped.
  - Browser: 261 passed.
  - No failures.

  Details are in transformation report §8–§9.
- **Work after that regression (trader-first UX, administrator dashboard and engine flow, News,
  Assistant, A-1 tokens, B-1/B-2/B-3, Risk Engine adversarial tests):** developed in a separate
  working copy. Not yet in the repository and not covered by the line above. It must get its own
  full regression after copy-back.

---

## 6. Historical phases and acceptance record

History is preserved as recorded. Nothing below has been upgraded by this roadmap.

| Phase / item | Scope | Status | Source |
|---|---|---|---|
| Phase 1 (weeks 1–2) | Data foundation, lifecycle | COMPLETED AND ACCEPTED | `phase-1-acceptance-report.md` |
| T0–T6, Phase 2.1, E1 | Live analysis pipeline, recency integrity | COMPLETED (committed) | status §27 |
| Phase 3 (account intelligence, 2026-11) | Account and broker intelligence | COMPLETED (committed) | status §7 |
| Phase 4 | Risk construction | COMPLETED (committed) | status §8 |
| P5.0 / P5.1 | Journal design and implementation | COMPLETED (committed) | `phase-5-architecture.md` |
| P6 … P6.2b.6b | Shadow evaluation, cost evidence, schema v5/v6, v6 production migration (2026-11-19) | Implemented, deployed, migrated | status §10–§13 |
| P6.2b.8 / .9 / .10 | Structural-target contract; browser backlog; clock-deterministic tests | IMPLEMENTED — AWAITING ACCEPTANCE (D2; deployed) | ledger L13–L15 |
| B7.1 / B7.2 | Frontend audit; shell | B7.1 complete; B7.2 IMPLEMENTED — AWAITING ACCEPTANCE (deployed) | ledger L16 |
| Roadmap Phase 1 (2026-11-25/27) | Shared strategy interface, autonomy policy, activation evidence | Implemented; superseded by the accepted Phase 3 | status §27 |
| **Phase 3 (four-strategy engine)** | TC2/BR1/RR3/LS1, coordinator v2, Gate5–Gate9 integrity | **COMPLETED AND ACCEPTED (2026-12-04)** | DD-34; `JOHANNA_PHASE3_IMPLEMENTATION.md` |
| **R-Phase 4** | Opportunity detection and ranking | **COMPLETED AND ACCEPTED (2026-12-05)** | ledger L3 |
| **R-Phase 5** | Decision intelligence | **COMPLETED AND ACCEPTED (2026-12-05)**. Journal v7 staged, not migrated | ledger L4 |
| **Phase 7** | Cost and risk engineering and frontend | Engineering and frontend **ACCEPTED**; phase as a whole **NOT COMPLETE** (D15 blocked) | ledger L5–L6, §12 |
| D16 | Production cost-gate pathway | COMPLETED AND ACCEPTED as a pathway (not a cost value) | ledger L7 |
| Phase 6 (ML) | Meta-model research | DEFERRED; specification filed 2026-12-09 | `research/2026-12-09_PHASE6_ML_META_MODEL_SPECIFICATION.md` |
| Gemini workstream (design, 2026-12-05) | Context-intelligence design | Design recorded; **implemented (mocks) 2026-12-09** under the desktop authorisation | `PHASE_6_GEMINI_IMPLEMENTATION_DESIGN.md`; §14 |
| Desktop transformation | Restructure, auth, workspaces, modes, account configuration, Gemini | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW (2026-12-09) | `JOHANNA_DESKTOP_TRANSFORMATION_REPORT_2026-12-09.md` |
| Replay framework | Historical replay, synthetic validation | Implemented; never run on registered real data (L12) | `JOHANNA_HISTORICAL_REPLAY_FRAMEWORK.md` |

### 6.1 Outstanding Phase 7 items (to revisit after the transformation, as agreed)

None of these is marked accepted.

| Item | What it is | Status |
|---|---|---|
| **F6** | `RISK_ENGINE_VERSION` 9: swap per rollover; no rounding up to the minimum volume | IMPLEMENTED — AWAITING ACCEPTANCE |
| **G9R-I1** | Phase 4 compares the analysis identity with the request | IMPLEMENTED — AWAITING ACCEPTANCE (post-review fixes not re-reviewed) |
| **DQ-A** | Cost-evidence workbench (temporary journals only) | IMPLEMENTED — AWAITING ACCEPTANCE |
| **D1-5** | Browser-failure classifier fix (bare `KeyboardInterrupt`) | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW (self-reviewed) |
| **D2** | P6.2b.8 / .9 / .10 and B7.2 reconciliation | IMPLEMENTED — AWAITING ACCEPTANCE |
| **D14** | Source CSV hash `83f60789…4489` re-verified | Awaiting the owner's confirmation |
| **D15** | Real cost evidence (commission, slippage bound, M15 holding period, Standard Cent confirmation) | **BLOCKED** (external evidence plus approval through D16) |
| **D16** | Production cost-gate pathway | ACCEPTED as a pathway. Production `COST_TERMS` **stays empty** until D15 records are approved |

---

## 7. Target architecture

All code lives inside `src/johanna/`. There is no top-level `platform/` package (it would shadow
the standard library). The protected root `data/` is never relocated or modified. Trading authority
stays in Python and never moves into frontend JavaScript.

| Domain | Package(s) | Responsibility | State |
|---|---|---|---|
| A. Desktop application | `web/` (ES modules: `shared/`, `public/`, `trader/`, `admin/`, `styles/`), `desktop/` | User experience; Edge app-mode shell | Implemented (2026-12-09). Alternative shells (e.g. pywebview, Tauri, Electron) need a dependency and approval; evaluation recorded in §9.6 |
| B. Backend and application services | `backend/` (`api`, `auth/`, `workspace_api`, `control`, `account_config`, `server`), `infrastructure/` | Auth, users, RBAC, settings, account configuration, API, service coordination, audit, operations | Implemented |
| C. Trading intelligence | `intelligence/` (`analysis/`, coordination, opportunities, decision cycle, `ai/`, explainer, edge) | Instrument discovery and eligibility (layer 1), independent instrument-level analysis (layer 2), cross-instrument coordination (layer 3), ML (future), Gemini context, decision coordination | Implemented except ML; multi-pair layers partial (§8.10) |
| D. Risk and portfolio | `risk/` | Portfolio-level intelligence (layer 4) and the deterministic Risk Engine (layer 5): sizing, exposure, limits, permissions, costs, currency, operating-mode policy | Implemented; costs empty; portfolio-level constraints partial |
| E. Execution and broker | `execution/`, `integrations/adapters/mt5.py` | Execution gateway (layer 6), MT5 connectivity, specifications, order lifecycle, verification, reconciliation, recovery | Read-only MT5 and manual logbook only. **Order lifecycle MISSING** |
| F. Data and persistence | `persistence/` | Market data, history, journal (v6 production, v7 staged), decisions, account configuration history, AI records, users, audit | Implemented; v7 migration needs approval |

**Authority order (fixed):** strategies propose (per instrument) → coordinator resolves
deterministically (per instrument) → opportunities are consolidated and coordinated across
instruments → Risk Engine decides, with portfolio-wide constraints → execution gateway
re-checks → broker.

**Multi-pair architecture (approved, RD-7; six layers; detail in §8.10):** 1 instrument discovery
→ 2 independent instrument-level analysis → 3 cross-instrument opportunity coordination →
4 portfolio-level intelligence → 5 deterministic Risk Engine → 6 execution gateway (hard-disabled).

ML and Gemini annotate candidates (shadow). Neither ever sits above the Risk Engine or the
deterministic resolver.

---

## 8. Trading engine roadmap

This is the largest section on purpose. Each subsection gives the current state, the target and
the work. "Work" is proposed unless it is marked authorised.

### 8.1 Market data infrastructure

| Topic | Current | Target / work | Status |
|---|---|---|---|
| Broker connectivity (read-only) | MT5 adapter, worker process, server clock checks | Supervised connection health with recovery (see §8.9) | Read-only: done. Supervision: MISSING |
| Instrument discovery and eligibility (layer 1) | Account intelligence reads `symbol_info` per supported pair; the universe is account-configuration instruments (or the watchlist) filtered by a fixed `SUPPORTED_PAIRS` (EURUSD, GBPUSD, USDJPY) | Discover the broker's instruments; validate symbol names and specifications; keep an explicit eligibility and availability status per instrument; the three reference instruments are a starting point, not a limit | **PARTIALLY IMPLEMENTED** (§8.10) |
| Tick and candle validation | T4 windows, closure classification, recency; M15 analysis supported since 2026-12-03 | Keep for every eligible instrument | Done for live H1/H4/D1 and M15 (M15 is the decision timeframe, DD-06). M15 **history**: BLOCKED |
| Multi-timeframe alignment | T0–T6 | Keep | Done |
| Historical data quality and provenance | Converter (H1 only), quality report, D14 hash evidence | M15 converter and inspector; per-instrument readiness; provenance records | **BLOCKED** (L10: D-EV-2/-3, export approvals) |
| Freshness and missing-data detection | Recency integrity; stale states shown | Alerting while unattended (§8.9) | Partial |
| Symbol specifications, bid/ask, spread monitoring | Account intelligence; cost evidence collector (USC) | Spread history for cost evidence; ZAR-account specifications when available | Partial |
| Continuity and recovery | Peer continuity work (T4) | Automatic gap recovery for the decision cycle | Partial |

**Two separate readiness questions:**

- **Live market-data readiness:** largely met for the three reference instruments (M15, H1, H4, D1).
- **Historical backtesting readiness:** not met. It needs M15 coverage, conversion and registered
  datasets (L10–L12).

### 8.2 Market analysis and market-state intelligence

| Topic | Status |
|---|---|
| Technical features, structure, trend and volatility, support/resistance, sessions | COMPLETED AND ACCEPTED (T0–T6) |
| Multi-timeframe context inside strategies | COMPLETED AND ACCEPTED |
| H4 Option B informational context | DEFERRED (approved as a direction only; needs a scoped authorisation) |
| Independent analysis context per instrument (no shared candles, indicators, levels, evidence or specifications) | Implemented per cycle member (`MarketAnalysisService.analyse` keyed by symbol and timeframe); explicit isolation tests to be added (§8.10) |
| Timeframe policy | M15 is the only decision-eligible timeframe (DD-06). H1, H4 and D1 are context or research, never independently decision-eligible; higher-timeframe information informs M15 only where the accepted strategy contract allows it |
| Explicit market-regime identification model | MISSING (research; must be evidence-led) |
| Liquidity context beyond LS1's sweep detection | MISSING (research) |

No future analysis is implied to exist.

### 8.3 Strategy engine

All four strategies are implemented behind one contract. They were accepted as engineering with
Phase 3 on parameters marked `PROVISIONAL_UNVALIDATED` (K8). **None has demonstrated a trading edge
on real data.**

| Requirement | TC2 trend continuation | BR1 breakout retest | RR3 range reversal | LS1 liquidity sweep |
|---|---|---|---|---|
| Explicit contract and reason codes | Done (exact vocabulary) | Done | Done | Done |
| Candidate rules, entry, stop and target, invalidation | Done (T6 / TC1–TC6, V1/V2) | Done | Done | Done (`sweep_extreme` stop) |
| Timeframe requirements | M15 decision-eligible; H1/H4/D1 research-only or context (DD-06) | Same policy | Same policy | Same policy |
| Market-condition suitability | Trend states | Break and retest | Range states | Sweep and reclaim |
| Historical replay support | Framework; c2 dataset prepared, never registered or run (L12) | **MISSING** (replay covers TC only) | **MISSING** | **MISSING** |
| Parameter validation | Proposed improvements (TC-I series) | D6 plan only | D6 plan only | D6 plan only (RQ-LS-3) |
| Strategy-specific performance evaluation | None on real data | None | None | None |

**Work:**

1. Extend replay to all four strategies. This needs approval, because it changes the coordinator
   fingerprint.
2. Run unfiltered baseline replays on registered data, with a one-time out-of-sample claim (D11/D12).
3. Carry out the D6 parameter research.
4. Change parameters only after offline validation and explicit approval.

### 8.4 Candidate coordination and decision intelligence

- **Accepted:** coordinator v2 (no voting, no priority; integrity failures block every preference),
  R-Phase 4 ranking and R-Phase 5 final decision.
- **Kept:** the default outcome is NO_TRADE. Resolution is deterministic and decisions keep their
  provenance.
- **Not allowed:** arbitrary AI scores, and generative models overriding a decision.
- **Cross-instrument coordination (layer 3):** opportunities from every analysed instrument are
  consolidated into one opportunity set and ranked deterministically (accepted, R-Phase 4). A
  strong opportunity never suppresses another valid one except through deterministic portfolio
  and Risk Engine constraints, with full provenance.
- **Contract change approved, not implemented (RD-10):** the accepted final-decision rule puts the
  whole cycle into WAIT (`CYCLE_INCOMPLETE`) when any M15 member is incomplete. RD-10 approves
  per-instrument decision isolation. The proposal
  (`plans/2026-12-09_RD10_PER_INSTRUMENT_DECISION_ISOLATION_PROPOSAL.md`) is **approved in
  principle**, and its owner decisions are resolved (conservative exposure bound, narrow
  allowlist, integer contract versions). **Implementation is deferred**; the current rule stays in
  force until then.
- **Work:**
  - duplicate-candidate prevention across scheduled cycles (with §8.9);
  - ranking calibration against outcomes, after evaluation evidence exists.

### 8.5 ML candidate-quality evaluation

See §13.

### 8.6 Gemini Trading Intelligence

See §14.1.

### 8.7 Risk Engine and portfolio management

The Risk Engine is deterministic and authoritative (version 9, with F6 awaiting acceptance).

| Input / control | State |
|---|---|
| Per-trade risk, daily loss limits, gross and net reward:risk 1:2 | Implemented (net UNVERIFIED while costs are empty) |
| Balance and equity; currency handling | Implemented for USC. ZAR **fails closed** (unit not confirmed by tick values; conversion source hierarchy decided, RD-6, not yet implemented) |
| Spread | Live spread used |
| Commission, slippage, swap and rollover | Calculators implemented (swap verified for the three instruments). **Production values empty (D15)** |
| Concurrent and correlated exposure (layer 4) | Structural correlation of each opportunity with trusted exposure (same symbol or shared currency leg) in the opportunity set; statistical correlation limit and risk allocation in the Risk Engine (Phase 7). Portfolio-wide aggregate constraints across the whole universe partial. The number of opportunities is never a reason to increase risk |
| Account restrictions and permissions | Operating-mode policy and readiness (2026-12-09); autonomy policy hard-disabled |
| Fail-closed behaviour, audit | Implemented |

**Rules:**

- Never set costs to zero.
- Never assume a fixed conversion rate.
- Never change production `COST_TERMS` without approved evidence.

**Work:**

- D15 evidence, then approval through D16;
- ZAR conversion per the RD-6 source hierarchy, with recorded provenance;
- portfolio-level exposure limits;
- launch-time limits and circuit breakers (baseline plan W7).

### 8.8 Execution engine (a major workstream)

**Current state:**

- `ExecutionGateway` is the only caller of `submit` (checked statically). It re-runs the Risk
  Engine.
- `DisabledExecutionService` refuses every order.
- The MT5 adapter has **no order functions** and **no `order_send`**.
- The trade logbook records the user's own trades by hand.

**Target:** the complete order lifecycle. Building it and activating it are separate milestones.

| # | Lifecycle step | Status |
|---|---|---|
| 1 | Order intent creation | Partial (plans and proposals exist) |
| 2 | Permission verification | Partial (mode policy, readiness, gateway) |
| 3 | Risk Engine approval | Done (gateway re-check) |
| 4 | Order submission (`order_send`) | **MISSING. REQUIRES SEPARATE APPROVAL** to implement, and again to activate |
| 5–6 | Broker acknowledgement; fill verification | MISSING |
| 7–8 | Partial fills; rejected orders | MISSING |
| 9 | Slippage measurement | MISSING (feeds cost evidence) |
| 10 | Stop-loss and take-profit verification | MISSING |
| 11 | Pending-order management | MISSING |
| 12 | Position monitoring | Partial (inactive monitoring module) |
| 13–14 | Modification and closure where authorised | MISSING. Positions are never closed silently (mode rule) |
| 15 | Broker reconciliation | Partial (inactive module) |
| 16 | Duplicate-order prevention | MISSING (idempotency keys required) |
| 17–18 | Disconnection handling; restart and recovery | MISSING |
| 19 | Emergency stop | Done for the agent (withdraws plans, stops entries, reports positions); broker-side behaviour MISSING |
| 20 | Audit and incident investigation | Partial |

**Delivery stages (each separately reviewed):**

1. Design and failure-mode analysis.
2. A simulated broker, with fake MT5 order semantics including partials, rejections and
   disconnects.
3. A dry-run executor that records exactly what it would send (Dry-Run Readiness Gate).
4. A demo or controlled-environment executor (separate approval).
5. Live (Live Execution Authorisation Gate).

### 8.9 Autonomous operation and reliability

**Three separate capabilities, each with its own implementation and activation boundary:**

| Capability | What it is | Build | Activation |
|---|---|---|---|
| **A. Multi-pair analysis** | Analysing every eligible instrument in a cycle (§8.10) | Approved requirement (RD-7); partially implemented | Runs only when a cycle is requested; no approval beyond RD-7 needed to analyse |
| **B. Scheduled scanning** | Starting cycles automatically on the configured schedule (M15 closes) | Authorised (DD-05 as amended, RD-2): design, implementation, simulation, controlled dry-run testing | **Inactive by default. Activation REQUIRES SEPARATE APPROVAL** |
| **C. Autonomous execution** | Placing and managing authorised orders | Execution engine MISSING (§8.8) | **Hard-disabled. REQUIRES SEPARATE APPROVAL** and the Live Execution Authorisation Gate |

Building A does not activate B; building B does not activate C.

| Need | Current | Work |
|---|---|---|
| Continuous monitoring and decision scheduling on M15 closes (all four strategies) | On request only; shadow scheduler covers H1/H4/D1 and TC2 only, OFF | Scheduled multi-pair cycle reusing the shadow scheduler's windows, dedup and recovery (B1). **Building is AUTHORISED (DD-05 as amended, RD-2)**: architecture, implementation, simulated-data and controlled dry-run testing, monitoring and failure-handling design. **Inactive by default; activation REQUIRES SEPARATE APPROVAL** |
| Durable cycle journaling | Production v6; v7 staged | v7 migration with a pre-migration backup (B2). **REQUIRES SEPARATE APPROVAL** |
| Supervision and recovery | None (B3) | Supervised restarts with backoff, an operator alert, a backup schedule |
| Session awareness | Sessions module | Use in scheduling |
| Account health checks, state reconciliation | Partial, inactive | Activate after review (approval) |
| Permission revocation and emergency shutdown | Mode lowering and emergency stop implemented | Broker-side shutdown behaviour |
| Observability | Logs, status band, readiness | Long-running metrics and alerting |
| Unattended operation testing | None | Soak tests in a controlled environment |

**Before unattended operation can be considered safe, all of these are needed:**

1. a scheduled cycle;
2. durable journaling;
3. supervision and recovery;
4. reconciliation;
5. alerting;
6. a tested emergency shutdown;
7. accepted Gate F;
8. explicit activation approval.

### 8.10 Multi-pair architecture (approved requirement, RD-7)

**Principle:** Johanna is a multi-pair algorithmic trading system. It continuously understands the
whole eligible universe, analyses each instrument independently, coordinates opportunities across
the portfolio, and lets the deterministic Risk Engine govern what may proceed. Selecting a pair
changes only the detail view.

**Status: approved requirement, PARTIALLY IMPLEMENTED. Not accepted.** Its implementation and
acceptance are tracked here and in WS6c, separately from this roadmap amendment.

#### 8.10.1 The six layers

| Layer | Responsibility | Rules |
|---|---|---|
| 1. Instrument discovery | Discover the instruments available through the configured broker and account; validate broker symbol names and specifications; keep an explicit eligibility and availability status per instrument | Initially EURUSDc, GBPUSDc and USDJPYc, as reference instruments, not a permanent limit. Unavailable, malformed, stale or unsupported instruments fail closed individually |
| 2. Independent instrument-level analysis | Per instrument: acquire and validate data; features, structure, volatility and timeframe context; TC2/BR1/RR3/LS1 where applicable; generate and rank its opportunities; ML (when available); Gemini (when enabled); submit to the Risk Engine | Candles, indicators, levels, strategy evidence, specifications and decision state are never shared between instruments |
| 3. Cross-instrument coordination | Consolidate opportunities from all eligible instruments and evaluate them together | The universe is one portfolio, not separate accounts |
| 4. Portfolio-level intelligence | Currency correlation and shared exposure; open positions and pending orders; aggregate exposure and risk capacity; overlapping or conflicting opportunities; concentration from different trades expressing one currency move | No arbitrary suppression; deterministic constraints; full provenance |
| 5. Deterministic Risk Engine | Final authority, with portfolio-wide constraints | NO_TRADE default; no AI or ML override; nothing bypasses account- or portfolio-level checks |
| 6. Execution gateway | Existing permissions and safety controls | Multi-pair analysis never authorises execution; execution stays hard-disabled |

#### 8.10.2 Verified implementation status (2026-12-09, from the integration path, not names)

| Capability | Integration path and evidence | Status |
|---|---|---|
| Multiple instruments in one analysis request | `POST /api/decision/cycle` and `POST /api/workspace/control/scan` → `ControlService.scan` → `DecisionCycleService.run(members)` with 1–4 members (`opportunities.validate_members`); tests `test_r45_*` | Cycle: **COMPLETED AND ACCEPTED** (R-Phase 4/5, 2026-12-05). Scan wiring from the workspace: **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** (2026-12-09) |
| Independent per-instrument analysis state | One `MarketAnalysisService.analyse(symbol, timeframe)` per member (bars keyed by symbol and timeframe), its own strategy suite, coordinator decision and Risk Engine assessment | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** for the isolation property: no test asserts cross-instrument isolation explicitly |
| Concurrent analysis | Members run in sequence inside one cycle (one MT5 worker); one scan at a time (scan lock) | **MISSING** as concurrency. Sequential multi-instrument analysis works |
| Dynamic instrument discovery | Universe = account-configuration instruments or watchlist, filtered by fixed `SUPPORTED_PAIRS` (3); per-symbol `symbol_info` reads; no enumeration of the broker's instruments; no eligibility status per instrument | **PARTIALLY IMPLEMENTED** |
| Cross-instrument candidate aggregation | `build_opportunity_set` consolidates and ranks all members' opportunities; `final_decision.resolve` | **COMPLETED AND ACCEPTED** (R-Phase 4/5) |
| Portfolio-wide correlation and exposure | Structural correlation per opportunity against trusted exposure (shared currency leg); one exposure sample per cycle; statistical correlation limit and allocation in the Risk Engine (Phase 7 engineering, accepted) | **COMPLETED AND ACCEPTED** for the current three-instrument scope. Aggregate constraints for a larger universe: PARTIALLY IMPLEMENTED |
| Instrument-specific failure isolation | Analysis: a failing member is recorded `incomplete` and the others are still analysed (accepted). Decision: any incomplete **M15** member puts the whole cycle into WAIT (`CYCLE_INCOMPLETE`; `test_an_incomplete_m15_member_fails_closed`) | Analysis isolation: **COMPLETED AND ACCEPTED**. Decision isolation: **conflicts with RD-7** (owner decision, §8.10.3) |
| No silent truncation (RD-11) | Fixed 2026-12-09: `ControlService._universe` reports every configured instrument that is not scanned (`unsupported`, `duplicate`, `cycle_limit`) in `excluded_instruments` on each scan; the supported universe (3) and the four-member limit are unchanged. Tests in `test_operating_modes.py` | **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW** |
| Multi-instrument dashboard | Trading page: ranked opportunities across instruments from the last scan; administrator Decision Cycle page: members and outcome. No per-instrument status board (eligibility, freshness, last success, errors, latency, coverage) | **PARTIALLY IMPLEMENTED** |
| Scan coverage, latency and skipped-instrument metrics | Not exposed | **MISSING** |
| Scheduled scanning | None; cycles run only on request | Build authorised (RD-2); **MISSING**; activation REQUIRES SEPARATE APPROVAL |

#### 8.10.3 Conflicts and owner decisions

1. **Cycle-level WAIT on one instrument's failure: RD-10.** You approved changing the accepted
   R-Phase 5 rule to per-instrument decision isolation, subject to a formal contract-change
   proposal and impact analysis first. The proposal is `plans/2026-12-09_RD10_PER_INSTRUMENT_DECISION_ISOLATION_PROPOSAL.md`. It covers:
   - the instrument-, portfolio- and system-level failure classes;
   - the invariants, including that failed instruments never produce decisions and that
     successful ones go through the full portfolio and Risk Engine path;
   - partial-cycle representation, journalling and audit;
   - every affected component and test;
   - acceptance tests A1 to A12, extended to A16 by the owner decisions.

   Status: **owner decisions resolved; proposal APPROVED IN PRINCIPLE (2026-12-09);
   implementation DEFERRED.** The decisions:
   - **Conservative exposure upper bound:** a failed instrument is never zero exposure; if it
     cannot be bounded, the cycle fails closed as portfolio-level; the correlated-risk limit is
     never loosened; the `PARTIAL_UNIVERSE_CORRELATION` note does not replace the adjustment.
   - **A five-category allowlist:** category 5 (a confined exception) is narrow, and no broad
     exception handling may classify a failure as instrument-level.
   - **Existing integer contract-version convention:** `OPPORTUNITY_SET_VERSION` and
     `FINAL_DECISION_VERSION` go to 2, with `r5.1-isolation` as a label only. Historical ids
     stay unchanged and nothing is ever overwritten or merged.

   The implementation sequence is:
   1. finish the UI/UX transformation and restructure;
   2. the Phase 7 independent reviews and acceptance decisions;
   3. revisit RD-10 against the restructured code;
   4. implement it and run A1 to A16 plus a full regression.

   Independent review stays outstanding (RD-13); the current rule stays in force.
2. **The four-member cycle limit: RD-11.** Kept until a separately reviewed and approved contract
   change. Instruments past the limit are reported (`cycle_limit`), never dropped silently.
3. **Universe beyond the three reference instruments: RD-11.** The three supported instruments
   are the initial universe. Each new instrument needs verified specifications, cost evidence
   (D15 scope) and Gate E evidence, and a separate decision.

#### 8.10.4 Proposed sequenced workstream (WS6c; deferred by RD-16)

**RD-16:** MP-1 to MP-4 do not start yet. The order is:

1. complete the authorised UI/UX redesign and file restructure;
2. return to the deferred Phase 7 reviews and acceptance decisions;
3. revisit MP-1 to MP-4 and confirm their sequence with the owner.

The RD-11 exclusion report, implemented separately, is the only part of MP-1 already done.

| Step | Scope | Approval needed |
|---|---|---|
| MP-1 | Report skipped instruments instead of silent truncation; per-instrument status, freshness, last success, error and latency recorded on each scan; coverage metrics | None beyond RD-7 (no contract change) |
| MP-2 | Explicit isolation and failure-isolation tests through the real cycle (two or three instruments with distinct synthetic data; one failing) | None |
| MP-3 | Portfolio market overview in the desktop: all monitored instruments, eligibility, freshness, market context, strategy activity, ranked opportunities, exposure and correlation, NO_TRADE reasons, isolated errors, coverage and latency. Selecting an instrument opens detail only | None |
| MP-4 | Instrument discovery: enumerate the broker's instruments read-only; eligibility status per instrument; configuration-driven universe instead of a fixed constant | Read-only MT5 use in testing; adding instruments to the eligible set needs Gate E evidence per instrument |
| MP-5 | Decision isolation (RD-10: approved in principle; implemented after the RD-10 sequence) and a universe beyond four members (separate contract change, RD-11) | RD-10 proposal review; separate approval for the four-member limit |
| MP-6 | Scheduled multi-pair scanning on M15 closes, reusing shadow-scheduler windows, dedup and recovery; inactive by default; simulated and controlled dry-run tests | Build authorised (RD-2); **activation REQUIRES SEPARATE APPROVAL** |
| MP-7 | Concurrency, only if measured latency needs it, within broker rate limits | Design review |

#### 8.10.5 Acceptance criteria (automated tests and controlled simulation; Gates A and F)

1. Multiple eligible instruments are analysed in the same cycle.
2. Selecting an instrument for the detail view does not stop or change analysis of the others.
3. Each instrument keeps isolated data, indicators, strategy evidence, levels, specifications and
   decisions.
4. A failure on one instrument does not prevent successful analysis of the others (and, once
   conflict 1 is decided, the agreed decision behaviour is demonstrated).
5. Opportunities from several instruments are ranked and coordinated at portfolio level,
   deterministically and reproducibly.
6. Correlated and shared-currency exposure is considered before any potential execution.
7. Scan coverage, failures, skipped instruments, freshness and latency are observable.
8. No duplicate cycle runs for the same instrument, timeframe and candle.
9. No live order can be placed as a consequence of this work.

**Boundaries:** opportunity count never increases risk; NO_TRADE stays the default; execution
stays disabled; scheduled scanning stays inactive until approved.

## 9. Desktop platform roadmap

The full platform is authorised. It was implemented on 2026-12-09 and needs independent review and
Acceptance Gate A.

### 9.1 Public experience and onboarding

| Item | Status |
|---|---|
| Landing page, product explanation | Implemented |
| One-time first Administrator setup (console code, atomic, closes permanently) | Implemented |
| Sign-in, logout, session expiry, access denied | Implemented |
| No public self-registration | Kept (administrators create accounts) |

### 9.2 Trader workspace

These pages are implemented on real backend data. Unavailable information is labelled, and nothing
is fabricated:

- Dashboard, Trading, Markets, Agent, Positions, Journal
- Performance (money, R and % of balance), Guardrails, News (calendar; headlines UNAVAILABLE)
- Notebook, Johanna Intelligence, Sanctuary, Academy
- Settings, including Account Configuration (read-only for Traders)

**Required next (RD-7, §8.10.4 MP-3):** a portfolio-wide market overview of every monitored
instrument (eligibility, per-instrument freshness and analysis status, market context, strategy
activity, opportunities, consolidated ranking, exposure and correlation, NO_TRADE reasons,
isolated errors, coverage and latency). The selected instrument controls only the detail view.
Status: PARTIALLY IMPLEMENTED (ranked opportunities exist; the overview does not).

### 9.3 Administrator workspace

| Item | Status |
|---|---|
| Admin dashboard, users, audit, strategies, research (shadow, costs and evidence, models and replay), configuration, operations, AI & Intelligence | Implemented |
| Dedicated ML and models workbench with live model metrics | Depends on §13 (placeholder pages show research state only) |
| Execution operations console | Depends on §8.8 |

Administrators cannot bypass the Risk Engine.

### 9.4 UI/UX design

- **Implemented:**
  - black, charcoal and lime design tokens; floating glass navigation;
  - minimum text of about 12 px; keyboard focus; reduced motion;
  - loading, empty, error and unavailable states; responsive layouts.
- **Inspiration:** EdgeFlo, for design and feature ideas only.
- **Evaluation (§17.2):** formal accessibility audit, chart interactions and animation review.

### 9.5 Internal restructuring

Implemented within `src/johanna/`. Functionality, tests and evidence are preserved, and root
`data/` is untouched. Post-restructure full regressions are recorded (§5.3).

**Remaining:** an independent architecture review (§17.1).

### 9.6 Desktop shell evaluation

| Option | Dependency | Decision |
|---|---|---|
| Edge app mode (chosen) | None (uses installed Edge) | In use |
| pywebview | New Python dependency | Would need approval |
| Tauri / Electron | New toolchains | Would need approval; moves packaging out of Python |

**Revisit if:** offline packaging, auto-update or tray features become requirements.

---

## 10. Authentication and security

| Requirement | State |
|---|---|
| First-run setup: one-time, user-chosen credentials, atomic, concurrent-claim protection, permanent closure, no hard-coded credentials | Implemented |
| Password hashing | scrypt (standard library). **Argon2id preferred: REQUIRES SEPARATE APPROVAL** (new dependency) |
| Server-side sessions; HttpOnly, SameSite=Strict cookies; CSRF on every write | Implemented |
| Rate limiting | Sign-in failures (in memory); AI limits (persisted) |
| Session expiry, logout, revocation | Implemented |
| Password reset | Administrator-issued temporary password, with a forced change. Self-service reset: MISSING (needs an email or out-of-band channel decision) |
| User management: create, suspend and reactivate, revoke sessions, role assignment, audit, last-administrator protection | Implemented. Invitations: MISSING (optional) |
| RBAC enforced on every protected endpoint; browser roles not trusted | Implemented (`backend/auth/permissions.py`) |
| **Default-deny authorisation (RD-9)** | **Remediated 2026-12-09; IMPLEMENTED — REQUIRES INDEPENDENT REVIEW.** Until then, an unclassified route required Administrator (not reachable by Traders or anonymous callers, so not exploitable by them), but about 25 real routes, including the shadow-scheduler enable switch, per-user administrator actions, shadow research, cost readiness and workbench, reconciliation and logbook writes, were protected only by that fallback, and any future unclassified route would have been reachable by an administrator without review. Now every registered route has an explicit rule at its previous level; an unclassified method and path is `DENY` and answers 404 for everyone, administrators included. Tests: `test_every_registered_route_is_explicitly_classified`, `test_previously_defaulted_routes_keep_administrator_level`, `test_unclassified_routes_are_refused_even_for_an_administrator` (§10.1) |
| Independent security testing | **Required** (§17.4, Gate B) |

### 10.1 Security findings to carry into Gate B

- **Default-deny (RD-9):** remediated as above; **not accepted**. Independent review is
  outstanding (RD-13), and acceptance waits for the clean regression evidence (§5.3). The route-classification test enumerates the
  routes from the backend tables by hand, so a new backend route must be added to both the table
  and the test; an automatic cross-check against the dispatch tables is recommended for Gate B.
- **Scheduler activation locked in the backend (RD-12), 2026-12-09:**
  - `ShadowEvaluationService` is built by the application with activation locked, and no
    configuration, preference or API route can unlock it;
  - `POST /api/shadow/scheduler {"enabled": true}` answers 403 `activation_not_authorised`, for
    administrators too, and writes nothing;
  - a stored "enabled" from before the lock does not resume the scheduler at start-up (state
    `locked`);
  - disabling always works;
  - the Operations page shows LOCKED.

  Only tests of the built capability simulate authorisation, through the test-only helper
  `tests/shadow_activation.py`. Status: **IMPLEMENTED — REQUIRES INDEPENDENT REVIEW.** The
  future M15 scheduler (WS6a) must use the same lock.
- **Market-data refresh (not a scheduler):** the live quote and bar refresh behind the dashboard
  (`market_monitoring_enabled`, on by default since November) is read-only market data and is
  unchanged. It does not scan, decide or trade.
- **Shadow-scheduler audit actor:** the setting change is audited with actor `user`, not the
  signed-in username. Recommended fix for Gate B.

---

## 11. Account configuration and risk preferences

These are two separate concepts.

| | Account configuration | Personal risk preferences |
|---|---|---|
| Contents | Broker, account type, currency, leverage, identifier (keyed digest only), MT5 server, symbol specifications, contract sizes, tick values, volume limits, spread, commission, swap, execution conditions | Risk per trade, daily loss tolerance, exposure preferences, trading restrictions |
| Authority | MT5 data is authoritative where verified. User values are used only where the broker does not expose a value, and are labelled with provenance and status | **Per user** (RD-5). Each user's preferences are constrained by installation-wide hard limits set by an Administrator, which sit inside the fixed Risk Engine policy |
| State | Implemented (2026-12-09): reconciliation, discrepancies, append-only history, material-change rules | **PARTIALLY IMPLEMENTED.** Today preferences are installation-wide configuration and enforcement comes from the Risk Engine policy. Per-user preferences and Administrator hard limits are AUTHORISED — NOT STARTED (WS5) |

**Rules:**

- **Effective risk policy = the strictest applicable restriction** among the Risk Engine policy,
  the Administrator's installation-wide hard limits and the user's own preferences. A user can
  only tighten, never loosen, a limit set above them: **a Trader can never override an
  installation-wide hard limit.**
- Changing the account currency never silently changes risk tolerance.
- A material account change triggers revalidation and invalidates readiness. While Autonomous mode
  is active the change is refused.

**Currencies:**

- **USC (initial target):** the Exness Standard Cent configuration is a reference, not a hard-coded
  assumption.
- **ZAR:** supported in configuration and display.
- **ZAR sizing:** fails closed until a confirmed unit and an approved conversion source exist.
- **Conversion source hierarchy (RD-6):**
  1. verified broker/MT5 account and instrument specifications, for live calculations;
  2. broker-provided conversion rates, where available;
  3. an explicitly approved external FX data provider, only where necessary. **Deferred (RD-14):**
     broker/MT5 data has priority. If a provider becomes necessary, a comparison of data quality,
     historical coverage, latency, licensing, cost and operational reliability comes before any
     recommendation.
- **Every conversion records** its source, currency pair, timestamp, verification status and the
  rate applied.
- **Historical research** uses historically appropriate conversion data, never today's rate.
- **Missing, stale or conflicting** critical conversion information fails closed.
- **ZAR journal records:** need an approved schema migration (the currency CHECK allows only `USC`
  and `USD`).
- **USC validation never automatically qualifies ZAR;** each needs its own Gate E evidence.

---

## 12. Operating modes

These are three modes of one product, not separate products or subscriptions.

| Mode | Behaviour | State |
|---|---|---|
| Manual | You decide and trade; Johanna provides analysis, context, guardrails, journal, education and research | Implemented |
| Assisted | Johanna prepares plans; you approve each one explicitly before any execution | Implemented. Approved plans meet the disabled execution boundary |
| Autonomous | Johanna monitors, evaluates and manages trading within verified permissions | Mode and readiness implemented. **Autonomous execution REQUIRES SEPARATE APPROVAL** and depends on §8.8–§8.9 and Gates C, E, F and G |

**Autonomy is a separate permission:**

- Lowering the mode or stopping revokes agent permission immediately.
- Manual features keep working in every mode.
- Positions are never closed automatically because autonomy was turned off.
- Open positions and pending orders are preserved and reported.
- The emergency stop is always available; release requires an administrator.
- Reactivation needs a fresh readiness check.

---

## 13. ML research

**Status:** DEFERRED. This is roadmap Phase 6 (U-1), and it waits for Phase 7 acceptance. A
specification was filed on 2026-12-09. Nothing has been trained.

**Objective:** evaluate the quality of candidates produced by Johanna's own strategies. Predicting
market direction is not an initial goal.

| Stage | Content | Status / dependency |
|---|---|---|
| 13.1 Data readiness | M15 coverage, conversion, registered datasets | BLOCKED (L10) |
| 13.2 Replay for all four strategies | Unfiltered baseline replay | MISSING (§8.3) |
| 13.3 Features and labels | Candidate feature specification; label construction without leakage | Specification only |
| 13.4 Models | Logistic Regression baseline; one gradient-boosting model | Not started |
| 13.5 Validation | Chronological development, validation and untouched out-of-sample periods; expanding walk-forward; purging and embargo; calibration | Designed |
| 13.6 Analysis | By strategy, symbol and regime; against the unfiltered baseline and a random filter | Designed |
| 13.7 Shadow integration | Versioned, reproducible models, shown as annotations | Not started |
| 13.8 Enforcement | Filtering live candidates | **Separate acceptance decision** (Gate C plus explicit approval) |

**Other rules:**

- Advanced models (LSTM, TFT, Chronos) are considered only if the sample size, data quality and
  evidence justify them.
- ML stays distinct from Gemini. There is no combined score.

---

## 14. Gemini and the Johanna Assistant

### 14.1 Gemini Trading Intelligence (Pillar A)

**Status:** IMPLEMENTED — REQUIRES INDEPENDENT REVIEW (2026-12-09). Mocks only.

**What it does:** a contextual assessment of an existing candidate covering news, economic events,
market context, volatility risk, contradicting evidence and uncertainty.

**Output:** a versioned structure (`johanna.ti.v1`) with one of `SUPPORTIVE`, `NEUTRAL`, `CAUTION`
or `INSUFFICIENT_EVIDENCE`, stored in separate append-only audit records.

**What it never does:**

- generate candidates;
- change entry, SL, TP or size;
- override the Risk Engine;
- approve or execute.

It runs in shadow mode only. Any influence on decisions would need Gate D plus explicit approval;
none is proposed.

**Evaluation budget (RD-3, 2026-12-09):** no paid Gemini calls are authorised. Work continues with
mocked responses, schema validation, context testing, failure handling and cost estimation. When
that is complete, Claude prepares a **controlled evaluation budget proposal** covering the expected
number of requests, estimated token consumption, estimated cost, usage limits, model selection
and evaluation objectives. It is submitted for separate approval before any paid request.
Status of the proposal: **not yet prepared**.

### 14.2 Johanna Assistant (Pillar B)

**Status:** IMPLEMENTED — REQUIRES INDEPENDENT REVIEW.

- **Scope:** read-only conversation about markets, decisions, risk, education, research, journal
  and performance interpretation, and platform help.
- **Grounding:** role-filtered context. It never invents balances, positions, prices, performance,
  decisions or news.
- **Limits:** it cannot execute or change settings.
- **Fallback:** deterministic evidence explanations, labelled as not AI, are always available.

### 14.3 Gemini settings

Implemented:

- a master switch, plus switches for Trading Intelligence and the Assistant (the master overrides
  both);
- provider and model configuration;
- usage and estimated cost;
- last success, errors and connection status;
- confirmation when disabling during a request;
- audited changes.

**Independence:** disabling Gemini leaves strategies, ML, the Risk Engine and Manual mode
untouched. Disabling autonomy leaves Gemini untouched.

**Deployment gate:** `integrations.gemini_enabled = false` and no key configured.

**Real calls REQUIRE SEPARATE APPROVAL** through the budget proposal (RD-3, §14.1); tests use mocks.
Mock-based testing and evaluation proceed within the existing authorisation. **Gate D's entry
criteria are not permission to make paid calls;** real calls, paid usage and live evaluation
samples each need the owner's explicit approval and an agreed budget.

**Original design records:** `PHASE_6_GEMINI_INVESTIGATION.md` and
`PHASE_6_GEMINI_IMPLEMENTATION_DESIGN.md`. The "PHASE_6" prefix is historical; Gemini is a
separate workstream.

---

## 15. Implementation workstreams

Workstreams are not strictly sequential (see §16). No dates are committed.

| WS | Objective | Status | Key dependencies | Deliverables | Acceptance | Approvals / blockers |
|---|---|---|---|---|---|---|
| **0** Current-state reconciliation | One authoritative roadmap; reconciled decisions | This document (2026-12-09) | — | Roadmap; updated status and handover pointers | Owner review | — |
| **1** Architecture and desktop foundation | Shell, boundaries, domains | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW | — | Edge app shell; domain map (§7) | Gate A (architecture part of §17.1) | Other shells need a dependency |
| **2** Internal restructuring | Domains inside `src/johanna/` | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW | WS1 | Restructured tree; backup; regressions | §17.1 review; full regression | — |
| **3** Complete UI/UX | All screens and states | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW | WS2, WS4 | 11 areas, both workspaces | Gate A | — |
| **4** Authentication and users | Secure access, RBAC | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW | — | Auth service, gate, permissions, audit | Gate B | Argon2id dependency |
| **5** Account and risk configuration | Dynamic accounts; USC/ZAR | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW (ZAR partial) | WS4 | Profiles, provenance, history, readiness; per-user risk preferences under Administrator hard limits (RD-5); RD-6 conversion records | Gate E | External FX provider (if needed) needs approval; journal CHECK migration |
| **6** Trading engine development (6a scheduling and reliability; 6b execution engine; **6c multi-pair architecture, §8.10.4 MP-1 to MP-7**) | Scheduling, journaling, supervision, portfolio limits, execution engine, reliability, multi-pair layers 1–4 | Mixed (see §5.1); execution **MISSING** | Phase 7 closure; v7 migration (DD-05 amended: build authorised, activation not) | §8.7–§8.10 deliverables (including the multi-pair status board and scan observability); simulated broker; dry-run executor | Gates E and F; Dry-Run Readiness Gate | v7 migration, scheduler activation, `order_send`, MT5 test environment: each REQUIRES SEPARATE APPROVAL |
| **7** ML research | Candidate-quality evidence | DEFERRED | Phase 7 acceptance; M15 data; replay for all four strategies | Datasets, baselines, models, OOS report | Gate C | Data exports, replay extension and enforcement each need approval |
| **8** Gemini integration | Context intelligence and assistant | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW | WS4 | Services, settings, audit, UI; mocked validation and cost estimation; evaluation budget proposal (RD-3) | Gate D | Real calls (billing) after the budget proposal is approved |
| **9** Product integration | End-to-end in all modes | IN PROGRESS (platform integrated; engine-dependent flows pending) | WS3–WS8 | End-to-end tests; regressions | Gate A | — |
| **10** Independent evaluation | §17 programme | AUTHORISED — NOT STARTED (programme defined here) | WS9 for the platform parts; WS6/WS7 for the engine parts | Specifications, evidence, defect register, acceptance reports | Gates A–F | Independent reviewers |
| **11** Controlled operational readiness | Controlled non-live dry run; recovery tests | Not started | WS6, Gate F | Dry-run report | Dry-Run Readiness Gate | Any MT5 use for the dry run needs approval; D15 costs |
| **12** Live readiness and authorisation | Explicit decision to trade | Not started | All of the above | Evidence pack | Gate G / Live Execution Authorisation Gate | **Explicit recorded owner authorisation** |

**Phase 7 carry-over:** the items in §6.1 are revisited now that the transformation is
implemented. Their acceptance decisions can proceed in parallel with WS10.

---

## 16. Dependencies and critical paths

### 16.1 Critical path 1: a functional, accepted desktop platform

```
WS1–WS5, WS8 (implemented 2026-12-09)
  → independent review (§17.1–§17.4, §17.6 platform parts)
  → defect remediation
  → Gate A (product) + Gate B (security) + Gate D (AI, mocks)
```

This path does not depend on the engine being autonomous.

### 16.2 Critical path 2: a validated autonomous trading engine

```
Complete the authorised UI/UX redesign and restructure (RD-16)
  → Phase 7 reviews and closure (D15 evidence → D16 approval; F6/G9R-I1/DQ-A/D1/D2 decisions; D14)
  → v7 journal migration (approval)
  → WS6a: M15 scheduled multi-pair cycle + supervision/recovery (build authorised, RD-2; inactive until activation is approved)
  → WS6c (RD-16: after the UI/UX and restructure completion and the Phase 7 reviews):
    multi-pair MP-1..MP-4, then MP-5 (RD-10 proposal reviewed; four-member limit separately)
  → WS6b: execution engine (design → simulated broker → dry-run executor)       ┐
  → M15 data (L10) → replay for 4 strategies → baseline OOS (D11/D12) → WS7 ML    ┘ in parallel
  → Gates C, E, F
  → WS11 controlled non-live dry run (Dry-Run Readiness Gate)
  → Gate G review → Live Execution Authorisation Gate: explicit recorded authorisation (separate decision)
```

### 16.3 Work that can run in parallel now

- Platform independent review (path 1).
- Owner decisions on the Phase 7 carry-over items.
- D15 evidence gathering, which is the owner's external task.
- Execution-engine design and simulated broker (no MT5, no orders).
- Completion of the authorised UI/UX redesign and restructure (first, per RD-16).
- Independent review of the default-deny, scheduler-lock and RD-11 changes (RD-13).
- Owner review of the RD-10 proposal.
- M15 converter design (approval needed before the extension is built).

### 16.4 Main blockers

| Blocker | Blocks | Owner |
|---|---|---|
| D15 cost evidence | Phase 7 closure; net reward:risk; any APPROVED proposal; ML cost-aware labels | Owner (external evidence) |
| v7 migration approval | Durable decision cycles; autonomy | Owner |
| Scheduler activation (DD-05 amended: building authorised, activation not) | Unattended operation | Owner (separate approval) |
| M15 history (L10) | Replay, ML, strategy validation | Owner approvals (exports, converter) |
| `order_send` / execution approval | Execution engine beyond simulation | Owner |
| Independent reviewers (none appointed yet) | Gates B–G and the critical parts of A | Owner to appoint |

---

## 17. Comprehensive evaluation programme

**What this phase is:** a major phase in its own right, not ordinary regression testing. It begins
for each pillar when that pillar's implementation is complete.

**Independence (RD-4):** Claude must not be the sole evaluator of its own implementation.
Independent review is a **required** acceptance criterion for every critical area: security, the
Risk Engine and account calculations, quantitative methodology, ML evaluation, Gemini behaviour,
execution safety and operational reliability. **No independent reviewer has been appointed yet**;
appointments are the owner's. The owner retains final project acceptance and every live-trading
authorisation decision.

**Outputs:**

- formal evaluation specifications;
- reproducible evidence;
- independent review records;
- a defect register with severities (critical, high, medium, low);
- remediation tracking and retest evidence;
- formal acceptance reports.

| Track | Scope | Gate |
|---|---|---|
| 17.1 Architecture and code quality | Module boundaries, dependency graph, cycles, duplication, maintainability, backend/frontend separation, persistence boundaries, migration correctness, performance, technical debt | A |
| 17.2 Product and UI/UX | Every screen and workflow (Trader and Administrator); navigation, responsiveness, accessibility, keyboard, failure states, visual consistency, animation, usability, desktop performance | A |
| 17.3 Functional and integration | End-to-end workflows; API behaviour; MT5 in an authorised test environment; market data, news, journal, notebook, performance, settings, users, account and mode changes; errors and recovery | A |
| 17.4 Security | Authentication, sessions, password storage, CSRF, rate limiting, RBAC, API authorisation, privilege escalation, data leakage, audit integrity, input validation | B |
| 17.5 Quantitative and trading | TC2/BR1/RR3/LS1 per instrument; cross-pair correlation and shared-currency exposure in results; portfolio-level risk allocation; deterministic ranking and reproducibility across the universe; baseline replay; ML filtering; out-of-sample and walk-forward; calibration; false positives and negatives; expectancy, drawdown, profit factor, frequency; regime and symbol sensitivity; spread, slippage, commission, swap; cost-assumption sensitivity. **No profitability claim without reproducible evidence** | C |
| 17.6 Gemini | Schema validation, context correctness, historical/live separation, unsupported claims and hallucinations, contradictions, insufficient evidence, outages, rate limits, cost, latency, usefulness (both capabilities), permission isolation, privacy | D |
| 17.7 Account and risk | USC and ZAR calculations, conversion (RD-6 records), specifications per instrument, tick values, sizing, daily limits, exposure aggregated across instruments, portfolio-level risk allocation, per-user preferences under Administrator hard limits (RD-5), spread and swap, missing or stale data, configuration changes, historical provenance | E |
| 17.8 Execution and autonomy | Submission, acknowledgement, partials, rejections, duplicates, SL/TP verification, pending orders, position management, reconciliation, disconnection and restart recovery, revocation, emergency stop, outstanding positions. Controlled environment only | F |
| 17.9 Performance and reliability | Startup, resources, memory, long-running stability; multi-instrument scan coverage; concurrent processing and resource consumption; instrument-state isolation; duplicate-cycle and duplicate-candidate prevention; instrument-specific failure isolation (one instrument's failure never interrupts the others' analysis); data freshness and scan latency; recovery after instrument, provider or broker failure; polling, logging and monitoring | F |
| 17.10 Independent review | Independent review is required for critical risk logic, execution safety, account calculations, quantitative methodology, ML leakage and validation, Gemini behaviour, security boundaries, architecture | All |

**No live orders are authorised by this programme.**

---

## 18. Formal acceptance gates

These are product acceptance gates (A–G). Gate G contains two separately named live-trading
gates (decision RD-1, 2026-12-09), which replace the "Gate A / Gate B" names used in
`plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md`:

- **Dry-Run Readiness Gate:** establishes readiness in a controlled, non-live environment. Nothing is sent to a
  broker. **Read-only access to the real Exness account is not authorised (RD-15):** no MT5
  connection, credential access or live account retrieval during the dry run without separate
  explicit approval.
- **Live Execution Authorisation Gate:** a separate, explicit, recorded authorisation by the owner to send live orders
  (at reduced launch limits).

**Passing the Dry-Run Readiness Gate does not authorise live trading.** The Dry-Run Readiness Gate is evidence for Gate G; the
Live Execution Authorisation Gate is the separate decision that concludes it.

**Rules for all gates:**

- No gate activates Autonomous mode by itself.
- Passing software tests does not prove profitability.
- Passing quantitative evaluation does not authorise live execution.

| Gate | Objective | Entry criteria | Required tests and evidence | Acceptance criteria | Blockers today | Independent reviewer | Approval |
|---|---|---|---|---|---|---|---|
| **A** Product and functional | The platform works as specified | WS1–WS3, WS9 platform scope complete; full regressions green on both interpreters | §17.1–§17.3 specifications and results; browser suite; screenshots; defect register | No open critical or high defects; every screen uses real data or labels its absence; portfolio market overview meets §8.10.5 criteria 2 and 7 | Independent review not started | Required (architecture, UX); not yet appointed | Owner |
| **B** Security and permissions | Access control is sound | WS4 complete | §17.4 test plan; penetration-style tests of RBAC, CSRF, sessions; audit-integrity checks | No privilege escalation; no secret leakage; all routes authorised on the server | Argon2id decision; independent test | **Required** (security); not yet appointed | Owner |
| **C** Quantitative and ML | Strategies, and ML if used, show credible evidence | Registered datasets; replay for all four strategies; costs approved (D15) | §17.5: baseline OOS, walk-forward, calibration, cost sensitivity, random-filter comparison | Pre-registered criteria met out of sample, including costs; leakage review passed | D15; M15 data; replay extension | **Required** (methodology, ML evaluation and leakage) | Owner. ML enforcement is a separate decision |
| **D** AI and Gemini | Gemini behaves safely and usefully | WS8 complete; mocks green; mocked validation, context, failure and cost-estimation work complete; budget proposal (RD-3) approved | §17.6 with an approved, budgeted live sample | Valid schemas; no unsupported claims in the sampled review; outages handled; privacy upheld; no decision authority | Budget proposal not yet prepared; real-call approval | **Required** (Gemini behaviour); not yet appointed | Owner (and billing approval) |
| **E** Account and risk | Calculations and limits are correct per account and per user | WS5 complete (including RD-5 and RD-6); D15 records approved; account pinned | §17.7: per-currency calculation tests against broker specifications; configuration-change tests | Correct sizing and limits for each supported account currency; effective policy is always the strictest restriction; every conversion carries source, pair, timestamp, status and rate; fail-closed on missing, stale or conflicting data | D15; RD-5 and RD-6 implementation | **Required** (Risk Engine, account calculations); not yet appointed | Owner |
| **F** Operational reliability and safety | The engine can run and recover safely | Scheduled multi-pair cycle (built, activation locked in the backend as for the shadow scheduler, RD-12), v7 journaling, supervision, simulated-broker execution engine complete | §17.8–§17.9 in a controlled environment: soak tests, failure injection, recovery, reconciliation, emergency stop | Recovery without duplicate orders or lost state; complete audit; tested shutdown; multi-pair criteria §8.10 met (per-pair isolation, failure isolation, no duplicate cycles, observable coverage and latency) | Execution engine missing; v7 | **Required** (execution safety, operational reliability); not yet appointed | Owner |
| **G** Live readiness (separate) | Decide whether to trade real money | Gates A–F accepted; Dry-Run Readiness Gate passed; verified account, broker specifications and costs; launch limits, circuit breakers and kill switch tested | Evidence pack | Owner's evidence-based judgement | Everything above | **Required** (execution safety, operational reliability); not yet appointed | **Live Execution Authorisation Gate: explicit recorded owner authorisation** |

---

## 19. Deferred work

| Item | Deferred until | Source |
|---|---|---|
| Phase 6 ML | Phase 7 accepted | ledger §4 |
| H4 Option B context | Scoped authorisation | L19 |
| B7.3 (old plan) | Superseded by the desktop transformation; residual items folded into §9 | ledger §4 |
| Shadow scheduler; monitoring, reconciliation and notifications activation | WS6 and activation approval (D8) | L21 |
| Ranking calibration | Outcome evidence | readiness report |
| Self-service password reset; invitations | A channel decision | §10 |
| Alternative desktop shells | A packaging need, plus dependency approval | §9.6 |
| Advanced ML models (LSTM, TFT, Chronos) | Evidence that justifies them | §13 |
| Legacy timestamp decisions (D9), void c2 intermediate (D13) | The owner's decision | L20 |

---

## 20. Approval boundaries

### Not authorised unless separately approved

- live order placement;
- implementing or activating `order_send`;
- operating the real Exness account;
- activating autonomous execution;
- changing production `COST_TERMS`;
- a production journal schema migration (v7, currency CHECK);
- activating unattended schedulers;
- deployment and service restarts;
- installing new dependencies (including Argon2id);
- Git commits and pushes;
- deleting or overwriting protected evidence;
- modifying the protected root `data/`;
- paid Gemini calls.

### Always preserved

- deterministic Risk Engine authority;
- NO_TRADE as the default outcome;
- the execution hard-disable;
- the production schema;
- existing evidence;
- account and cost verification requirements;
- the Dry-Run Readiness Gate and the Live Execution Authorisation Gate kept separate.

### Already authorised (no repeated approval needed)

- the complete product transformation, UI/UX redesign and internal restructuring;
- documentation, design, mocked integrations, tests and evaluation planning.

### Rule

Ask for approval only when work crosses a protected boundary or materially expands scope.

---

## 21. Definition of the intended final product

Johanna is finished when **both** of these hold:

- **The engine (Pillar A)**, on a verified account with approved costs:
  - analyses every eligible instrument independently and coordinates opportunities across the
    portfolio (§8.10);
  - runs scheduled four-strategy decision cycles (once activation is approved);
  - evaluates candidates with deterministic rules, plus shadow-tested and separately accepted ML and
    Gemini context;
  - sizes and limits risk deterministically;
  - executes only authorised orders and verifies every fill, stop and target;
  - manages and reconciles positions;
  - recovers from failures without duplicates or lost state;
  - audits every step;
  - has accepted gates C, E and F, and an explicit live authorisation (the Live Execution Authorisation Gate).
- **The platform (Pillar B)**:
  - is secure (Gate B), complete and accessible (Gate A);
  - shows only real, provenance-labelled information;
  - keeps every feature working in Manual mode;
  - makes the engine's reasoning, state and controls understandable;
  - integrates Gemini safely (Gate D).

**Profitability must be demonstrated through reproducible empirical evidence, never assumed.**

---

## 22. Document traceability

This roadmap supersedes the following roadmap statements. Each one is kept as history and now
points here.

| Document | Conflict | Action taken |
|---|---|---|
| `JOHANNA_CURRENT_STATUS.md` §17 (and roadmap aspects of §16, §18–§22, §26) | Pre-December plan; strategies 2–4 "not implemented"; execution only a minor item | §17 replaced by a pointer; the old table kept under a "superseded" heading; banner added |
| `B71_IMPLEMENTATION_ROADMAP.md` | B7.3–B7.7 increments | Superseded note added (replaced by the desktop transformation) |
| `product-direction-review.md` §F | 2026-11 revised roadmap | Superseded note added |
| `CLAUDE_HANDOVER_2026-12-07.md` (R13, R14: "Gemini sequencing unresolved") | Gemini now implemented with mocks; sequencing set here | Note added in `CLAUDE_HANDOVER_ADDENDUM_2026-12-09.md` |
| `plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md` | Its Gate A and Gate B names collide with the acceptance gates | Kept unchanged (filed record). Its Gate A is the Dry-Run Readiness Gate and its Gate B the Live Execution Authorisation Gate (RD-1, §18) |
| `PHASE_6_GEMINI_*` | "Phase 6" prefix | Explained (§14); unchanged |
| `JOHANNA_OUTSTANDING_WORK_REGISTER.md` | Superseded earlier by the ledger | Unchanged |

### Conflicts between documentation and code found on 2026-12-09

| Conflict | Resolution |
|---|---|
| This roadmap's first version said H1 was the decision-eligible timeframe (§8.3) | Corrected: code and DD-06 make M15 the only decision-eligible timeframe (`opportunities.DECISION_TIMEFRAME`, `final_decision`) |
| Shadow evaluation, shadow intents, notifications and their API filters still use H1/H4/D1 and TC2 only | Consistent with their history (P6, pre-M15); they are inactive research infrastructure, not decision paths. Any M15 extension is part of WS6a |
| The replay framework and history converter are H1-only | Known gap (L10–L12); M15 replay needs approvals |
| Cycle-level WAIT when any M15 member is incomplete conflicts with RD-7 failure isolation | RD-10: proposal approved in principle with owner decisions RD-10.1–10.3; implementation deferred |
| The roadmap's first version said unlisted routes default to Administrator | Remediated to default-deny (RD-9, §10); review outstanding (RD-13) |
| The RD-10 proposal suggested a string contract version (`r5.1-isolation`); the code convention is integer module versions | RD-10.3: integer versions bumped, the label kept as a description only |
| The shadow-scheduler enable switch could start a scheduler despite the approval boundary | Locked in the backend (RD-12, §10.1) |
| `ControlService._members` silently truncated the universe | Fixed: explicit exclusion report (RD-11) |

### Open questions (for the owner)

Decided on 2026-12-09: RD-1 to RD-16, including the three RD-10 owner decisions (§23). Still open:

1. **Independent reviewers (RD-4, RD-13).** None is appointed. Outstanding reviews include
   default-deny, the scheduler lock, the RD-11 exclusion report, the desktop platform and the
   Gemini implementation.
2. **MP-1 to MP-4 sequence (RD-16).** To be confirmed after the UI/UX completion and the Phase 7
   reviews.

---

## 23. Decision register

Roadmap decisions recorded by the owner. Earlier decisions (DD-xx, D1–D16, DQ-A, U-1) stay in
their original records (`JOHANNA_CURRENT_STATUS.md`, `JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md`)
and are unchanged.

| ID | Date | Decision | Authorises | Does not authorise | Where applied |
|---|---|---|---|---|---|
| RD-0 | 2026-12-09 | Roadmap accepted in principle, subject to review of the final document | This document as the single source of truth once reviewed | Acceptance of any unresolved Phase 7 item | Whole document |
| RD-1 | 2026-12-09 | The live-trading gates are named the **Dry-Run Readiness Gate** (controlled non-live readiness) and the **Live Execution Authorisation Gate** (separate explicit recorded authorisation) | — | Passing the dry-run gate does not authorise live trading | §1, §8.8, §15, §16, §18, §20, §21 |
| RD-2 | 2026-12-09 | **DD-05 amended:** building the scheduled M15 decision-cycle capability is authorised | Architecture, implementation, simulated-data testing, controlled dry-run testing, monitoring and failure-handling design | Activating the scheduler; unattended background operation; connection to live execution; orders; autonomous execution. The scheduler stays **inactive by default** | §8.9, §8.10, §15 WS6, §16 |
| RD-3 | 2026-12-09 | No paid Gemini calls. Continue mocked work; then submit a controlled evaluation budget proposal (requests, tokens, cost, limits, model, objectives) | Mocked responses, validation, context testing, failure handling, cost estimation, the proposal | Any paid request before separate approval | §14, §15 WS8, Gate D |
| RD-4 | 2026-12-09 | Independent review is required for critical gates; Claude is never the sole evaluator of its own implementation; the owner keeps final acceptance and all live authorisation | — | No reviewer is appointed by this decision | §17, §18 |
| RD-5 | 2026-12-09 | Risk preferences are **per user**, constrained by Administrator installation-wide hard limits; the stricter restriction always applies; account configuration stays separate | Implementing per-user preferences and hard limits (WS5) | Loosening any Risk Engine policy | §11, §15 WS5, Gate E |
| RD-6 | 2026-12-09 | ZAR conversion source hierarchy: broker/MT5 specifications → broker conversion rates → an explicitly approved external FX provider. Every conversion records source, pair, timestamp, verification status and rate; historical research uses historical rates; missing, stale or conflicting data fails closed; USC never qualifies ZAR | Implementing the hierarchy and conversion records | Using any external FX provider before it is approved | §8.7, §11, Gate E |
| RD-7 | 2026-12-09 | **Multi-pair architecture approved** as a core product and engine requirement: six layers (discovery, independent instrument analysis, cross-instrument coordination, portfolio intelligence, deterministic Risk Engine, execution gateway); the three reference instruments are not a permanent limit; the selected pair controls only the detail view | Designing and building the architecture within the existing cycle and scheduler design (WS6c MP-1 to MP-4, MP-6 build) | Execution; scheduler activation; changing accepted decision contracts (MP-5) without a further decision; increasing risk because of opportunity count | §3, §7, §8.1–§8.4, §8.7, §8.9, §8.10, §9.2, §15, §17, §18, §21 |
| RD-8 | 2026-12-09 | Timeframe policy confirmed: M15 is the decision-eligible timeframe; H1, H4 and D1 are context or research; higher timeframes inform M15 only where the accepted contract allows; H4 Option B stays deferred (consistent with DD-06) | — | Changing strategy contracts, fingerprints, replay behaviour or production configuration | §8.1–§8.3, §22 |
| RD-9 | 2026-12-09 | Authorisation is **default-deny**: unclassified or unlisted protected routes never grant Administrator access | Remediation within the existing security authorisation (implemented 2026-12-09; not accepted; independent review outstanding) | — | §10, Gate B |
| RD-10 | 2026-12-09 | Change the cycle-level WAIT contract to **per-instrument decision isolation**, subject to a formal contract-change proposal and impact analysis first. **Owner decisions resolved; proposal approved in principle; implementation deferred** | Writing the proposal (done: `plans/2026-12-09_RD10_PER_INSTRUMENT_DECISION_ISOLATION_PROPOSAL.md`) | Implementation before the RD-10 sequence (UI/UX and restructure → Phase 7 reviews → revisit against restructured code → implement with A1–A16 and full regression) | §8.4, §8.10.3 |
| RD-10.1 | 2026-12-09 | Shared-currency exposure: the conservative exposure assumption plus the `PARTIAL_UNIVERSE_CORRELATION` note are approved. A failed instrument is never zero exposure. A defensible upper bound covers shared legs and direction. If the bound cannot be established, the cycle fails closed as portfolio-level. The correlated-risk limit is never more permissive. The note does not replace the quantitative adjustment | — | — | Proposal §4 (invariant 3), A5, A13, A14 |
| RD-10.2 | 2026-12-09 | Instrument-level allowlist approved: missing/stale M15 bars; invalid T4 window; unusable strategy suite; malformed/unavailable specification; an exception demonstrably confined to one instrument (narrow). Anything unrecognised, ambiguous or potentially shared is portfolio-level; no broad exception handling may classify a failure as instrument-level | — | — | Proposal §3, A2, A15 |
| RD-10.3 | 2026-12-09 | Use the existing contract-versioning convention (integer module versions; `r5.1-isolation` only as a label). Historical records and cycle ids unchanged; the new version and isolation outcome enter new cycle identity; never overwrite, merge or misidentify history; the audit trail distinguishes semantics | — | — | Proposal §5, A16 |
| RD-11 | 2026-12-09 | Keep the three supported instruments as the initial universe and the accepted four-member cycle limit; **no silent truncation**: every excluded instrument is reported with its reason | The exclusion report (implemented 2026-12-09; review outstanding) | Raising the limit or the universe without a separately approved contract change | §8.10.2, §8.10.3 |
| RD-12 | 2026-12-09 | Build the scheduler as a future capability; **activation stays unauthorised and is locked in the backend**, not only in the UI | The backend lock (implemented 2026-12-09 for the shadow scheduler; review outstanding); building the M15 scheduler with the same lock | Starting scheduled scanning, background monitoring or autonomous execution | §8.9, §10.1, Gate F |
| RD-13 | 2026-12-09 | Claude never marks its own security or contract changes as independently reviewed; review stays outstanding until a separate reviewer or process has examined the implementation and evidence | — | Inventing reviewers; marking gates accepted | §17, §18, every IMPLEMENTED — REQUIRES INDEPENDENT REVIEW status |
| RD-14 | 2026-12-09 | Defer choosing an external FX provider; broker/MT5 data first; a comparison (quality, coverage, latency, licensing, cost, reliability) before any recommendation | — | Using an external FX provider | §11 |
| RD-15 | 2026-12-09 | **Read-only access to the real Exness account stays unauthorised**: no MT5 connection, credential access or live account retrieval during the dry run without separate approval | — | Any real-account access | §18 (Dry-Run Readiness Gate) |
| RD-16 | 2026-12-09 | **MP-1 to MP-4 do not start yet.** Order: finish the authorised UI/UX redesign and restructure → Phase 7 reviews and acceptance decisions → revisit and confirm MP-1 to MP-4 | — | Starting MP-1 to MP-4 | §8.10.4, §16 |
