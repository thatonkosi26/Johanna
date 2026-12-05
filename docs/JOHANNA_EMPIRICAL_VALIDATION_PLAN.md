# Johanna — Empirical Validation Plan (research design, 2026-12-03)

**Status: ACCEPTED AS A DOCUMENT ONLY (D-EV-1, 2026-12-03).** D-EV-1 accepted. D-EV-2 to D-EV-21 and all Tracker approvals remain pending. No data collection, data registration, replay, backtesting, out-of-sample claim, or implementation is authorised by this acceptance.

Every stage, research decision (D-EV-2 to D-EV-21) and Tracker approval (Tracker D11, D12, DATA, D15, D16, SCHED, STRAT) remains pending and needs its own explicit approval. Acceptance record: `JOHANNA_EMPIRICAL_VALIDATION_REGISTER.md` §8.

*Previous status (kept for the record): PROPOSED — awaiting user acceptance. Documentation only.*

**Amendment 1 (2026-12-03), methodological review.** Documentation only. Nothing was implemented, run or collected, and no decision is recorded as approved. Changes:
- D-EV-4 now recommends option (b), with a mandatory sequence (§5.E.3);
- the null benchmarks are marked incomplete, with open questions (§5.B.5);
- open questions on opportunity-episode identity (§4.5);
- a spread and execution-cost accounting specification requirement (§5.D.5);
- three separate feasibility outcomes (§5.D.6);
- the Phase 3 Day 1 regression evidence (§1.6);
- new decisions D-EV-19 to D-EV-21 and new criteria AC-COST-6 to AC-COST-8.

**Amendment 2 (2026-12-03), final review findings.** Documentation only. No decision is approved and nothing was run. Changes:
- decision-ID namespaces (§0.1);
- the coordinator fingerprint (D-EV-17) as a mandatory prerequisite for confirmatory replay;
- a consistent Phase 3 regression gate (AC-ENG-8, D-EV-21, S3, §1.6);
- D-EV-18 clarified as a documentation-only reconciliation;
- explicit accounting for every confirmatory combination (S6, AC-OOS-7);
- the §5.B.5 benchmark reporting consolidated into one specification.

Nothing in this plan has been run:
- no data was collected, downloaded, registered or replayed;
- no source, test, strategy, parameter, version, risk policy or frozen contract was changed.

**No empirical validation has occurred.** This plan claims nothing about whether any strategy is profitable or effective. A negative or inconclusive result is a valid outcome of every stage.

**Companion register:** `docs/JOHANNA_EMPIRICAL_VALIDATION_REGISTER.md` (questions, risks, dependencies, decisions, acceptance criteria).

**Labels used throughout:**

| Label | Meaning |
|---|---|
| **[EXISTS]** | Confirmed in the repository or the research directory by inspection on 2026-12-03, with the file named |
| **[PROPOSED]** | A future capability or rule this plan proposes. Not implemented, not approved. Accepting this document (D-EV-1) does **not** approve any [PROPOSED] item |
| **[UNKNOWN]** | Not found. Recorded as unknown, not invented |
| `PENDING_USER_DECISION` | A value or choice that is yours to make. The plan does not guess it |

---

## 0. Summary

**The question.** Do Johanna's four strategies, and their coordination, identify opportunities with measurable value on real historical data, after realistic costs, under controlled comparison?

**The current state, in one paragraph:**
- A strict, leakage-guarded replay framework exists, but it replays **trend continuation only**, on **H1, H4 and D1**, using T6's decision path. It cannot yet evaluate the four-strategy suite, the coordinator or M15.
- One real dataset exists: the converted **EURUSDc H1** history (c2), outside the project. It is accepted with explicit exclusions but has never been registered or replayed.
- Costs are unverified: a cost research module exists but is inert, and production `COST_TERMS` is empty.
- There is no historical news or calendar archive, no ML code or dependency, and no demo execution path. Execution is disabled by policy.

**The plan.** Eight stages (A–H), ordered by dependency:

1. **A:** prove the data is fit.
2. **E (protocol part):** fix the chronological protocol before looking at any results.
3. **ENG:** extend the replay to the four-strategy suite, coordination and M15, reusing production code.
4. **B:** evaluate each strategy alone.
5. **C:** evaluate coordination against the independent strategies.
6. **D:** cost sensitivity, applied to B and C.
7. **E (confirmatory part):** a single, pre-registered out-of-sample confirmation.
8. **F, G, H:** later and separate. ML meta-filter, news/context veto and controlled demo comparison, each compared with the frozen baseline.

**What is needed from you.** Every stage starts only after your explicit approval. §10 lists the 21 decisions this plan needs from you.

### 0.1 Decision-ID namespaces

| Form | Namespace |
|---|---|
| `D-EV-1` … `D-EV-21` | Decisions of this empirical-validation plan (§10). D-EV-1 accepted 2026-12-03 (documents only); D-EV-2 to D-EV-21 `PENDING_USER_DECISION` |
| `Tracker D11`, `Tracker D12`, `Tracker DATA`, `Tracker D15`, `Tracker D16`, `Tracker SCHED`, `Tracker STRAT` | Existing approvals in the roadmap tracker (state v21). All PENDING there |
| `M15 D1` … `M15 D10` | Open decisions of `JOHANNA_M15_IMPLEMENTATION.md` |
| `protocol D4a` … `D4e` | Decisions of `JOHANNA_BASELINE_EVALUATION_PROTOCOL.md` §8 |
| `readiness-report D13`, `D14` | Decisions of `EURUSDc_H1_baseline_v1_c2_pre_replay_readiness_report.md` |
| `D-H4`, `D-C2`, `D-L1`, `D-ORCH-1` | Phase 2 Day 8 and Phase 3 Day 1 decisions |

A bare `D1`, `H1`, `H4` or `M15` written beside timeframes is a **timeframe**, not a decision.

---

## 1. Current state (inspected 2026-12-03)

### 1.1 Documents and code inspected

**Status and register:**
- `JOHANNA_CURRENT_STATUS.md`
- `JOHANNA_OUTSTANDING_WORK_REGISTER.md`
- the roadmap tracker (state v21, phase and task definitions for Phases 3–12)

**Phase 2:**
- `JOHANNA_PHASE2_DAY8_ACCEPTANCE.md` (§3 frozen contract v1, §4 H4, §8 finalisation)
- `phase2-multi-timeframe-interface-design.md`
- `JOHANNA_M15_IMPLEMENTATION.md`

**Strategies:**
- `JOHANNA_FOUR_STRATEGY_SPECIFICATION.md`
- `JOHANNA_FOUR_STRATEGY_IMPLEMENTATION.md` (§1–§12)
- `JOHANNA_STRATEGY_ACCEPTANCE_CRITERIA.md`
- `JOHANNA_STRATEGY_RESEARCH_REGISTER.md`
- `JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md` (headings and §4.4)

**Replay and validation:**
- `JOHANNA_BASELINE_EVALUATION_PROTOCOL.md`
- `JOHANNA_HISTORICAL_REPLAY_FRAMEWORK.md`
- `JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md`
- `JOHANNA_OOS_REGISTRATION_REPORT.md`
- `JOHANNA_REPLAY_FRAMEWORK_VALIDATION_REPORT.md`

**Data and costs:**
- `JOHANNA_HISTORICAL_DATA_COVERAGE_REPORT.md`
- `JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md`
- `JOHANNA_TRANSACTION_COST_EVIDENCE_MODULE.md`

**Research directory** (`C:\Users\thato\JohannaResearch\history\reports`), reports only and no candle data opened:
- `EURUSDc_H1_ACCEPTANCE_DECISION.md` (verdict)
- `EURUSDc_H1_ACCEPTANCE_DECISION_ADDENDUM_c2.md`
- `EURUSDc_H1_baseline_v1_c2_pre_replay_readiness_report.md`

**Source modules:**
- `src/johanna/replay/` (`runner`, `config`, `dataset`)
- `strategy_coordination.py`, `analysis/strategy_records.py`, `analysis/market_states.py`, `analysis/sessions.py`
- `shadow_evaluation.py`, `shadow_intents.py`
- `trade_logbook.py`, `trade_links.py`
- `activation.py`, `journal_store.py`
- `domain/news.py`, `adapters/economic_calendar.py`, `data_services.CalendarService`
- `pyproject.toml`

### 1.2 Existing capabilities confirmed

| Area | What exists [EXISTS] | Source |
|---|---|---|
| Strategies | Four strategies on one shared, read-only `StrategyContext`, each with its own contract result and decision record. Versions: Trend Continuation (TC) 2, Breakout and Retest (BR) 1, Range Reversal (RR) 3, Liquidity Sweep and Reversal (LS) 1. BR, RR and LS parameters are `PROVISIONAL_UNVALIDATED` (`strategies-provisional-2026-11-21`); TC parameters are "experimental defaults, not validated" | `analysis/strategies.py`, `strategy_params.py`, implementation doc §2, §7 |
| Statuses | `qualified` / `not_qualified` / `not_applicable` / `not_evaluable`, each with `reason_codes`; separate from the T6 outcome `NO_TRADE` (R1–R5) | implementation doc §12.5 |
| Coordinator | `strategy_coordination.coordinate`. Final states `NOT_EVALUABLE`, `NO_CANDIDATE`, `CONFLICT_NO_PREFERENCE`, `CANDIDATES_TIED`, `BELOW_ESTIMATED_MINIMUM`, `CANDIDATE_FOR_PHASE4_REVIEW`. Duplicate key: symbol, timeframe, direction, as-of and selected-level edges. Overlap defers same-direction candidates. Ranking by estimate, then cautions. No voting, no strategy priority | `strategy_coordination.py`, implementation doc §3 |
| Phase 4 | Constructs the coordinator-authorised candidate of any strategy, with the stop beyond the structure reference by 0.25 × ATR and the target at the selected level's near edge. Gross 1:2, then the net cost gate (empty `COST_TERMS` gives `UNVERIFIED`). Policy: 0.5% per trade, 2% daily | implementation doc §4; `risk_engine.py` (engine v7) |
| Frozen feature contract v1 | T1–T6 behaviour, the 661-candle window, closure rules, T2 limits and the HTF view as context only. FROZEN 2026-12-03 | Day 8 report §3, §8 |
| Historical evaluation protocol for strategies | Approved 2026-11-22: each evaluated candle is the decision candle of its own 661-candle window; T6 states for that candle are required; fail closed | implementation doc §11 |
| Replay framework | `johanna.replay` (`REPLAY_VERSION` 2, identity v3). Strict dataset validation that never repairs; one window per decision; decision at the close with a tick 0.5 s later; next-open fills; stop first on ambiguous candles; censoring at the period end; one position per combination; gross and net R metrics; ≥ 30 completed trades before R statistics are reported | replay framework doc; `replay/*.py` |
| Leakage controls | Prefix invariance and determinism tests. Period planner that never reads past `end_utc`. Pre-registration with a canonical registry. Claimed out-of-sample runs are final. Exploratory runs cannot read candles closing after 2023-09-01. Exact broker symbol for every role. Implementation fingerprint | boundary and OOS reports |
| Frozen protocol parameters | `FROZEN_PROTOCOL`: development 2019-01-01 → 2023-09-01, out-of-sample 2023-09-01 → 2026-11-01, warm-up 660, 5% gap flag, ≥ 30 trades. **Formal acceptance of the protocol document is still pending** | protocol doc, Status |
| Real dataset | `EURUSDc_H1_baseline_v1_c2_d51acdd392a6` (outside the project). Verdict `ACCEPTED_WITH_EXPLICIT_EXCLUSIONS`: 360 + 164 excluded candles, one unexplained gap (2025-09-03), 31 flagged session-boundary weeks, and costs unknown. **Never registered or replayed. The canonical registry directory does not exist** | research reports; registry directory absent |
| Cost research | `src/johanna/costs/`: evidence model, grades HIGH/MEDIUM/LOW/NONE, fail-closed calculator, `research.cost_aware_view` for replay results. Inert, with no real evidence. MT5 bar spreads grade at most LOW | cost module doc §11, §14–§17 |
| Shadow evaluation | P6.1 scheduler and P6.2a shadow intents. **Trend continuation only. Scheduler OFF** | `shadow_evaluation.py`, implementation doc §4 |
| Manual trade records | P5.2 logbook of trades you executed yourself (`MANUAL_UNVERIFIED`). Broker links are not activated (`403 not_activated`) | `trade_logbook.py`, `trade_links.py` |
| Activation and autonomy | Activation eligibility is evidence-based; `execution_permitted: False` always | `activation.py`, `autonomy.py` |
| Calendar | Normalised calendar contract and cache. Client for the current week only; live use disabled pending permission. `calendar_enabled = False` | `adapters/economic_calendar.py`, `config.py` |
| News | `NewsService` contract only. `UnimplementedNewsService`; `news_enabled = False` | `domain/news.py` |

### 1.3 Gaps (confirmed absent)

| Id | Gap | Consequence for validation |
|---|---|---|
| G-1 | The replay evaluates **only T6 trend continuation** (`runner` imports `evaluate_market_snapshot_with_validation`). It does not run `evaluate_strategies` or `coordinate` | Stages B (BR, RR, LS) and C cannot run until the replay is extended (ENG stage) |
| G-2 | The replay supports **H1, H4 and D1 only** (`REPLAY_TIMEFRAMES`). There is no M15 and no H4 context alignment | RQ-EV-7 (M15 with H4 context) needs a replay extension |
| G-3 | The replay's Phase 4 assessment (`replay/assessment.py`) is built for trend continuation's structure | Per-strategy construction must reuse Phase 4's own code for each strategy (C-H1) |
| G-4 | **Only EURUSDc H1 data exists.** There is nothing for GBPUSDc or USDJPYc, no M15, no H4 and no D1 | Defensible results need new, natively exported histories (Stage A) |
| G-5 | **No verified costs.** Bar spreads only (LOW grade); no commission, swap or slippage evidence; Tracker D15 and Tracker D16 pending | Net results are scenario-based until evidence exists (Stage D) |
| G-6 | **No historical calendar or news archive.** The calendar client reads the current week only | Stage G cannot be backtested until a point-in-time historical source is approved |
| G-7 | **No ML code and no ML dependency** (`pyproject.toml`: `pyarrow`, `tzdata` only) | Stage F needs a later, approved dependency and pipeline |
| G-8 | **No demo execution path.** Execution is disabled by policy; shadow covers trend continuation only | Stage H can only be designed now |
| G-9 | No trading-session (Asia/London/New York) definition. `analysis/sessions.py` models closures and the rollover window only | "Performance by session" needs a session definition (`PENDING_USER_DECISION`) |
| G-10 | No gap attribution for the 5% data-quality flag (OOS report §5: "not computed by the replay yet") | Data-quality acceptance needs it (ENG stage) |
| G-11 | No opportunity-episode grouping. The replay counts decisions and trades, and the coordinator keys duplicates per candle | Repeated qualification of one setup on consecutive candles would be double-counted (§4.3) |
| G-12 | Spread is priced in two places: replay fills include one constant assumed spread (per-candle `spread_points` unused), and the cost calculator prices entry and exit spread from those fills | Spread could be counted twice. An accounting specification is required (§5.D.5) |
| G-13 | No basis for verified-net feasibility (no verified cost evidence, no approved minimum grade) | Only gross and scenario-net feasibility can be reported (§5.D.6) |
| G-14 | Phase 3 Day 1 full regression not green on either interpreter (§1.6) | AC-ENG-8 is not met by the current state. Isolated re-runs are diagnostic only and cannot meet it |

### 1.4 Unknowns

| Id | Unknown |
|---|---|
| U-1 | How far back Exness MT5 history goes for M15 on the cent symbols. The protocol's 2016 start was set for D1, and M15 depth has never been checked |
| U-2 | The exact account type behind the `c` symbols, and its commission and swap terms. No broker document has been supplied |
| U-3 | Whether MT5 bar `spread_points` is a per-bar minimum, average or close value for this server. The cost module grades it LOW without settling this |
| U-4 | A licensed, point-in-time historical economic calendar (event time, impact and the time the information was available) |
| U-5 | Live latency and slippage. There are no recorded fills from Johanna-originated decisions |
| U-6 | The reviewer identity for past independent reviews (recorded as the user reported them) |

### 1.5 Inconsistencies noted (documentation only; nothing changed)

| Id | Finding |
|---|---|
| N-1 | The research register's parameter table (`JOHANNA_STRATEGY_RESEARCH_REGISTER.md` §1) still lists BR-P*, RR-P* and LS-P* as `NOT YET DEFINED`. Provisional values now exist in `strategy_params.PARAMETER_REGISTER` (implementation doc §7). Reconciliation is D-EV-18: documentation only |
| N-2 | The roadmap places **Phase 6 (ML and time-series validation, Jan 2027)** before **Phase 10 (Historical validation, Feb 2027)**. An ML filter can only be judged against a measured baseline (Stage F needs Stage B). Decision D-EV-15 |
| N-3 | The research register's standing constraint reads "No strategy combination, ranking, voting or ML before each strategy has independent evidence". The coordinator already exists in code and ranks deterministically, without voting. **Evaluating** coordination (Stage C) therefore follows per-strategy evidence (Stage B), which keeps the constraint for research purposes |
| N-4 | The baseline protocol scopes trend continuation on H1/H4/D1. It covers neither the four-strategy suite nor M15. Its periods are frozen in code, but **the document's formal acceptance is still pending** |

### 1.6 Current Phase 3 Day 1 status and regression evidence (recorded 2026-12-03)

Phase 3 Day 1 (integrated orchestration) is **paused, pending your review and acceptance**. It is not accepted, and its tracker card was not added or changed.

**Its verification was not green:**

| Check | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Focused tests (11 modules) | 694 passed, 0 failed | 694 passed, 0 failed |
| Full regression | 4,282 passed, **1 failed, 1 error**, 1 skipped | 4,282 passed, **1 failed**, 1 skipped |
| Freeze gate | 345/345 PERMITTED | 345/345 PERMITTED |
| Exit status (full regression) | **1** | **1** |

**The failures differ between versions:**
- **Python 3.13.3:** `test_browser_trades::test_link_without_a_recorded_trade_explains_and_creates_nothing`. During page load, the browser's DevTools connection was aborted (`ConnectionAbortedError`, WinError 10053): that is the **failure**. At teardown, headless Edge did not **exit** within 10 seconds, nor within a further 10 seconds after a forced kill (`subprocess.TimeoutExpired` in `browser_harness.close`): that is the **error**.
  - *Correction (2026-12-03, consolidated cycle):* this entry previously said Edge "did not start within 10 seconds, followed by a dropped connection". The traceback (`full_.venv.log`, Phase 3 Day 1 run) shows the order and nature above. Nothing failed to start.
- **Python 3.11.8:** `test_browser_smoke::test_late_answer_for_an_old_selection_cannot_overwrite_the_chart`. The sign-in form did not load, amid a Windows `ERR_NO_BUFFER_SPACE` network error.

**Context:**
- Both runs overlapped with the Phase 2 final-verification checks on the same machine.
- **Neither failure has been re-run in isolation.** An environmental cause is plausible but **unconfirmed**.
- **Tree stability:** `src`, `tests` and `scripts` were hashed before and after the run. The only difference is `src/johanna/analysis/closure.py`: the comment-only D-C2 edit made during the run under the Phase 2 finalisation brief. Its code is identical (identical AST; `COMPLETION_GRACE` and the T2 limits unchanged).

**Regression gate (consistent with AC-ENG-8, D-EV-21 and S3):**
- **AC-ENG-8 requires complete, successful full-suite runs on both Python 3.11 and Python 3.13.** The current state does not meet it.
- **Isolated re-runs of the failed browser tests are diagnostic only.** They cannot replace or satisfy the full-regression requirement.
- **The failures stay in the evidence.** These full-suite failures remain recorded as failures and are never erased or relabelled as passing. Meeting AC-ENG-8 needs new, complete full runs, reported beside these results.
- **The cause remains unconfirmed.** The environmental explanation stays unconfirmed unless new evidence supports it.
- **Phase 3 Day 1 remains pending your review.** This plan and its amendments authorise no Phase 3 Day 2 work and no replay-extension work.

---

## 2. Principles

1. **Production code only.** Every experiment runs the same strategy, coordinator and Phase 4 code as live evaluation (C-H1). There is no second implementation of a trading rule.
2. **Versions are fixed for an experiment.** Strategy versions, parameter set, feature contract v1, replay version and implementation fingerprint are recorded and never changed during an experiment. Any rule or parameter change is a new strategy version (Day 8 §3.13 change control).
3. **Chronological only.** No random shuffling as the primary validation method. Every boundary is a decision time.
4. **Pre-registration before results.** Research questions, metrics, periods, cost scenarios and decision rules are fixed and recorded before the data they are tested on is read.
5. **Out-of-sample is spent once.** It is consumed by a single claimed run per combination. The existing code enforces this.
6. **Gross and net are always labelled.** A zero-cost figure is a labelled reference, never the result (C-H4). Unknown costs are never zero.
7. **Fail closed, and count it.** `not_evaluable`, censored and unfilled outcomes are reported, never dropped.
8. **Research validity is not profitability.** Passing a research acceptance criterion means the experiment is valid and reproducible. Any statement about trading value needs separately approved thresholds (`PENDING_USER_DECISION`).
9. **Negative and inconclusive results are reported** with the same prominence as positive ones.

---

## 3. Research questions

| Id | Question (from the brief) | Answered in | Existing related ids |
|---|---|---|---|
| RQ-EV-1 | Does the four-strategy system identify opportunities with measurable predictive value? | B, C (against null benchmarks, §5.B.5) | RQ-TC-1 |
| RQ-EV-2 | How does each strategy perform independently? | B | RQ-TC-1, RQ-TC-4, RQ-BR-*, RQ-RR-*, RQ-LS-* |
| RQ-EV-3 | Does coordination add value compared with evaluating strategies independently? | C | RQ-X-1, RQ-X-2 |
| RQ-EV-4 | How often do strategies agree, disagree, overlap or conflict? | C (descriptive) | RQ-X-2, RQ-X-3, RQ-LS-3 |
| RQ-EV-5 | Is behaviour consistent across market regimes? | B, C (stratified by T6 states at decision time) | RQ-RR-6, RQ-LS-4 |
| RQ-EV-6 | How sensitive are results to transaction costs? | D | RQ-G-3, RQ-RR-3 |
| RQ-EV-7 | Does M15 with H4 context provide useful results? | B/C on M15; H4 used **descriptively** (§5.B.7) | M15 D1–M15 D10, D-H4 |
| RQ-EV-8 | Can a future ML meta-model improve selection without lookahead? | F | Roadmap Phase 6 |
| RQ-EV-9 | Can a future veto-only news/context layer improve decisions without overriding strategy logic? | G | Roadmap Phase 5 (calendar and event risk) |
| RQ-EV-10 | How do backtest findings compare with later controlled demo observations? | H | C-F3, roadmap Phases 11–12 |

---

## 4. Units of analysis and definitions

### 4.1 The funnel (existing terms)

```
candle close (decision time T)
  → T6 outcome (R1–R7; NO_TRADE = R1–R5)                       [EXISTS]
  → four strategy results: qualified / not_qualified / not_applicable / not_evaluable   [EXISTS]
  → coordination final state                                    [EXISTS]
  → Phase 4 construction (offline): rejected | gross_feasible_costs_unknown | net_feasible_under_assumptions   [EXISTS for TC; PROPOSED for BR/RR/LS]
  → simulation: unfilled | skipped_position_open | unresolved (censored) | completed   [EXISTS]
```

Each layer has its own "no", and they are never merged:
- the T6 outcome `NO_TRADE`;
- the strategy statuses `not_applicable` and `not_evaluable`;
- the coordinator states `NOT_EVALUABLE` and `NO_CANDIDATE`;
- the Phase 4 rejections.

### 4.2 Evaluation units

| Unit | Definition | Status |
|---|---|---|
| **Evaluation** | One strategy × one decision candle. Every one is counted, whatever its status | [EXISTS] (decision records) |
| **Candidate** | A `qualified` result | [EXISTS] |
| **Opportunity episode** | Consecutive qualified evaluations of the same strategy and combination, with the same direction, structure reference and selected-level edges, with no gap in qualification. The **first** qualified candle is the episode's decision; later ones are repeats | **[PROPOSED] concept; identity rules unresolved (§4.5)**, `PENDING_USER_DECISION` (D-EV-5) |
| **Cross-strategy duplicate** | Two strategies' candidates sharing the coordinator's duplicate key (symbol, timeframe, direction, as-of, selected-level edges) | [EXISTS] (coordinator) |
| **Overlapping opportunity** | Same combination and direction, different strategies, different levels, on the same candle. The coordinator treats these as correlated exposure and defers all but one | [EXISTS] |
| **Conflicting opportunity** | Qualified candidates in opposite directions on the same candle (`CONFLICT_NO_PREFERENCE`) | [EXISTS] |
| **Simulated trade** | A feasible Phase 4 construction filled at the next available price under the replay's rules | [EXISTS] |

### 4.3 Avoiding double-counting

Opportunities are counted in three views, and every report states which view each figure uses:

1. **Signal view (episodes):** one outcome per opportunity episode. This measures predictive value without counting the same setup twice.
2. **Trade view (per strategy):** one simulated position per strategy per combination at a time. Later candidates are recorded as `skipped_position_open`. This is the existing replay rule, applied per strategy.
3. **System view (coordinated):** only the coordinator's `CANDIDATE_FOR_PHASE4_REVIEW` preferred candidate is simulated, with one position per combination.

Cross-strategy duplicates count **once** in any combined figure, with both strategies credited in attribution tables. Each strategy's own figures still include them.

### 4.4 Outcomes (see §4.4.1 for feasibility)

| Measure | Definition |
|---|---|
| R | 1R = \|fill − stop\| (existing) |
| `gross_r` | Spread-inclusive, excluding commission, slippage and swap (Phase 4's gross convention). At zero spread it is labelled cost-incomplete |
| `net_r` | Only under a complete cost scenario (Stage D), labelled with the scenario id |
| Win / loss | A completed trade with R > 0 / R ≤ 0. Censored (`unresolved`) trades are neither and are reported separately |
| Holding duration | Candles and hours from fill to exit (existing) |

#### 4.4.1 Three feasibility outcomes (never merged)

Gross feasibility, scenario-net feasibility and verified-net feasibility are separate outcomes. They are defined in §5.D.6, and every report states which one it uses.

### 4.5 Opportunity-episode identity: questions to resolve before engineering (D-EV-5)

The episode concept (§4.2) is retained. It **cannot be implemented** until these questions are answered. No tolerance or rule is proposed here, and every item is `PENDING_USER_DECISION`.

| # | Question | What exists today |
|---|---|---|
| E-1 | **Structure-reference identity.** Which fields identify "the same" structure reference: price only, or price plus the candle time of the swing or extreme it comes from? | Each strategy's `structure_reference` field in its contract result; its exact contents differ by strategy (implementation doc §2) |
| E-2 | **Selected-level edge identity.** Are both edges compared, or only the near edge? Is the level's strength or touch count part of the identity? | The coordinator's duplicate key uses the selected-level edges (`strategy_coordination.py`) |
| E-3 | **Price comparison precision.** Exact equality of the stored values, equality after rounding to the instrument tick, or a tolerance? | No tolerance exists; Phase 4 rounds to the tick (`risk_engine._round_to_tick`) |
| E-4 | **Interruption.** Which non-qualified results end an episode: any `not_qualified`, or also `not_evaluable` (for example a data gap that makes the window R1)? Does a skipped candle (market closed) interrupt? | Statuses exist; no episode rule exists |
| E-5 | **Changed reference or level.** If the structure reference or selected-level edge changes while qualification continues, is that a new episode or the same one? | — |
| E-6 | **Separation.** Episodes are kept apart across broker symbol, timeframe, direction, strategy id and **strategy version**. Confirm that a version change always starts a new episode, and that episodes never span a period boundary (development to out-of-sample) | Version identities exist per result |
| E-7 | **Cross-strategy duplicates within episodes.** When two strategies' episodes share a duplicate key on some candles but not others, how is the overlap counted? | Duplicate key is per candle |

Until these are decided, the signal view (§4.3) cannot be produced. The trade view (one position per strategy at a time) does not depend on them.

---

## 5. Stages

Each stage below gives:
- objective;
- prerequisites;
- method;
- metrics;
- acceptance (ids refer to §6);
- explicitly deferred work.

### Stage A — Historical data readiness

**Objective:** establish, per instrument and timeframe, whether the data can support (a) exploratory research and (b) a defensible out-of-sample evaluation.

**Prerequisites:** D-EV-1 (plan accepted), D-EV-2 (data scope), Tracker DATA and Tracker D11.

**A.1 Required data [PROPOSED; scope `PENDING_USER_DECISION` D-EV-2]**

| Item | Requirement |
|---|---|
| Instruments | The live broker's exact symbols: `EURUSDc`, `GBPUSDc`, `USDJPYc` (the existing shadow and replay set; exact, case-sensitive). A different broker or feed is a different instrument |
| Timeframes | **M15 and H4**, natively exported, never resampled: M15 as the analysis timeframe, H4 as its context and as an analysis timeframe of its own. H1 and D1 under the existing protocol |
| Price basis | MT5 **bid** bars, with `spread_points` where the export provides it (graded LOW, U-3) |
| Time base | The broker server's clock, converted and verified to UTC bar-open times **before** replay. The replay never shifts time. Each new export goes through the same reassessment as EURUSDc H1 (`EURUSDc_H1_server_time_reassessment.md`): rollover-hour spread spikes, weekly open and close boundaries, inspector v3 week classification |
| Coverage | H1/H4/D1: 2016-01-01 → 2026-11-01 (protocol §3). **M15:** no period is fixed yet. Depth is U-1, and periods are `PENDING_USER_DECISION` (D-EV-3) |
| Warm-up | 661 closed candles per decision window (frozen; `required_candles()`). M15: 661 candles ≈ 6.9 trading days. **H4 context for M15:** the H4 window must itself be complete (661 H4 candles ≈ 5 months) before the first M15 decision |
| Storage | Outside the production `data/` directory (`scripts/run_replay.py` refuses `data/` paths). Converted with the existing converter (`history_conversion.py`) into the replay JSON format with instrument metadata |

**A.2 Quality checks [EXISTS except where marked]**

| Check | Mechanism |
|---|---|
| Completeness and duplicates | `replay.dataset.validate_candles` (strict, never repairs). The converter's validation JSON |
| Timestamp integrity | Alignment to the timeframe step. Strictly increasing order. Weekly boundary classification (inspector v3) |
| Missing candles | Weekend and holiday closures expected and classified. Unexplained gaps are **never filled**. They make windows R1 through the unchanged T3/T4 rules |
| Gap-caused R1 share | 5% data-quality flag (frozen). Attribution is **[PROPOSED]** (G-10) |
| Session and weekend handling | The existing T0 calendar (`EXNESS_T0_PROVISIONAL`, still provisional) and converter week classification. Flagged weeks are retained with flags, as for c2 |
| Exclusions | Explicit, listed and hashed (as for c2's 360 + 164). Never silent |
| Provenance | Source file SHA-256, converter code fingerprint, dataset fingerprint, rules file hash and acceptance decision document hash |

**A.3 Two readiness levels [PROPOSED]**

| Level | Allows | Requires |
|---|---|---|
| **Exploratory-ready** | Development-period runs only (decisions closing before 2023-09-01 under the existing guard). Used for mechanics checks, funnel counts and hypothesis generation. Never used as evidence of value | Dataset converted and validated; acceptance verdict recorded; server-time reassessment done |
| **Confirmatory-ready** | One claimed out-of-sample run per combination | All of the above, plus: full coverage of the pre-registered periods for **every** combination in scope; exclusions frozen; protocol accepted (Tracker D12, D-EV-3); experiment registered in the canonical registry |

**A.4 Current readiness (from inspection)**

| Combination | State |
|---|---|
| EURUSDc H1 | Dataset c2 exists, verdict `ACCEPTED_WITH_EXPLICIT_EXCLUSIONS`. Exploratory-ready **in substance**, but no registration exists and none is approved. The void intermediate `…_c2_4753e357f1b5` must not be used (readiness-report D13) |
| Every other combination (including all M15 and H4) | **UNAVAILABLE.** No file |

**Deferred:** acquiring any data; registering; any replay.

### Stage E (protocol part) — fixed before any result is read

This stage is listed early because its rules must be fixed **before** Stages B–D read any out-of-sample-eligible data. The confirmatory part is §5.E.

**E.1 Chronological design [EXISTS, extended where marked]:**
- **Development period:** 2019-01-01 → 2023-09-01. **Out-of-sample period:** 2023-09-01 → 2026-11-01 (frozen in code; document acceptance pending, Tracker D12).
- Boundaries are decision times. A candle closing exactly at the end is used for trade management only.
- Development results are used for data and mechanics checks and for **hypothesis generation only**. They never select parameters for the baseline versions.
- **M15 periods:** [PROPOSED], `PENDING_USER_DECISION` (D-EV-3). They should share the same calendar boundaries where M15 depth allows. If M15 history starts later than the development start, the M15 development period is shortened at its start, documented, and the out-of-sample period is never shortened (protocol §2.4).

**E.2 Walk-forward inside development [PROPOSED]:**
- **Use:** any study that selects anything, such as a future parameter version or an ML model.
- **Design:** anchored (expanding) training windows, each followed by a validation window. The window lengths and the step are `PENDING_USER_DECISION` (D-EV-8).
- **Labels need a bounded horizon `H`** in candles (a trade's outcome is known by entry + H at the latest). The baseline replay holds to stop or target with no limit, so a bounded horizon is a labelled variant for selection studies only. `H` is `PENDING_USER_DECISION` (D-EV-10, linked to M15 D4).
- **Purging:** drop training samples whose outcome window [decision, decision + H] overlaps the validation window.
- **Embargo:** after each validation window, skip at least H candles before the next training data.

**E.3 Out-of-sample usage rule (critical):**
- The registry allows **one** claimed out-of-sample run per combination (broker symbol + timeframe), whatever strategies or settings it covers. A run that does not include all four strategies and the coordinator would spend the period for the others.
- **Proposal:** the out-of-sample run per combination evaluates **all four strategies and the coordinator together**, in one registered configuration (requires ENG).
- **Proposal:** later strategy versions are confirmed on **new data** (history after 2026-11-01, or forward shadow), never on an already-claimed period.
- **When to claim** the out-of-sample run is `PENDING_USER_DECISION` (D-EV-4). The two options:
  - **(a)** claim it for the current baseline versions as soon as ENG is done;
  - **(b)** first finish the development-period research, then claim it once for the configuration you choose.
- **Recommendation (amended): (b).** The out-of-sample period must **not** be claimed as soon as the replay engineering is done.
- **Mandatory sequence:**
  1. Complete the exploratory development-period research (S4).
  2. Resolve every research-design decision relevant to the experiment: D-EV-5, D-EV-6, D-EV-7, D-EV-8, D-EV-9, D-EV-10, D-EV-16, D-EV-17, D-EV-19, D-EV-20.
  3. Freeze and hash the complete analysis plan (S5, AC-OOS-1).
  4. Confirm that every required dataset is confirmatory-ready and every required replay capability is accepted (AC-DQ, AC-ENG), including the coordinator in the implementation fingerprint (D-EV-17, AC-ENG-7).
  5. Register and claim the out-of-sample period **once** per combination, covering **all four strategies and the coordinator** in one registered configuration (S6).
- **Development findings are hypothesis-generating only.**
  - They must not be used to tune the current baseline versions and then describe that configuration as untouched.
  - If development research leads to any change of rules or parameters, the changed configuration is a **new strategy version**. It is reported as selected on development data and is confirmed on data its selection never touched.
  - The confirmatory run may test either the unchanged versions or new versions chosen on development data. Its report states which, and how they were chosen.
- **The one-time protection is unchanged:** no registry override, no re-claim, and no shortening of the out-of-sample period. A failed or interrupted run is reported. Any exception needs your explicit decision and a code change that alters the implementation fingerprint (OOS report, Update 2026-11-21).

**E.4 Parameter selection rules:**
- The baseline evaluation uses **current parameters unchanged**: provisional and unvalidated, recorded as such.
- Any parameter change is a new strategy version, chosen on development data only. It is confirmed only on data its selection never touched.

**E.5 Version tracking:**
- Every result carries:
  - `experiment_id` (registry identity v3) and dataset fingerprint;
  - config fingerprint and implementation fingerprint (which covers `analysis/*.py`, `risk_engine.py`, `replay/*.py`, `replay_registry.py` and `run_replay.py`);
  - replay version;
  - each strategy's id, version and parameter set.
- **Coordinator fingerprint (D-EV-17; mandatory prerequisite for confirmatory replay):**
  - `strategy_coordination.py` is **not** covered by the implementation fingerprint today (OOS report, Update 2026-11-21, item 6).
  - Because the confirmatory run evaluates the coordinator, the coordinator's implementation must be fingerprinted (as part of the registered implementation fingerprint) and recorded in the experiment record **before** the analysis plan is frozen (S5) and before any confirmatory registration (S6).
  - How this is achieved is D-EV-17, which stays `PENDING_USER_DECISION`. Until it is decided and implemented, **no confirmatory replay may be registered or claimed.**

**E.6 Randomness:** none in the baseline (deterministic code). Where resampling is used (bootstrap, §5.B.5), seeds are fixed and recorded.

### ENG — Replay extension (engineering prerequisite for Stages B, C and M15) [PROPOSED; needs separate approval D-EV-11]

**Capabilities required:**
1. Evaluate `evaluate_strategies` and `coordinate` at each decision candle, on the same window T6 uses. This applies the approved strategy evaluation protocol (implementation doc §11).
2. An offline Phase 4 construction per strategy, **reusing** `risk_engine`'s construction, target contract and rounding for each strategy's structure reference and selected level. The coordinator authorisation check is applied in the system view only.
3. M15 replay with H4 context aligned causally: only H4 candles closed by the M15 decision time, as `analysis/timeframes.py` does live. H4 context is recorded, never passed to strategies (contract C-HTF-1).
4. Per-strategy position tracking (trade view) and episode grouping (signal view).
5. Gap-caused R1 attribution (G-10).
6. All four strategies and the coordinator in **one** registered run per combination (E.3).
7. Spread and cost accounting implemented exactly as the approved specification (§5.D.5, D-EV-19), with the double-count guard (AC-COST-6).
8. The three feasibility outcomes recorded separately (§5.D.6).
9. The coordinator (`strategy_coordination.py`) included in the implementation fingerprint, as decided under D-EV-17. This is mandatory before any confirmatory replay.

ENG cannot start its episode grouping before D-EV-5 is decided (§4.5), or its accounting before D-EV-19 is decided.

**Engineering acceptance:** AC-ENG-1 to AC-ENG-9 (§6.2).

**Deferred:** anything that changes a strategy, the coordinator, Phase 4 or contract v1.

### Stage B — Baseline strategy evaluation

**Objective:** measure each strategy independently, with rules and versions unchanged: TC v2, BR v1, RR v3, LS v1.

**Prerequisites:** Stage A confirmatory-ready for the combinations in scope; E.1–E.6 fixed; ENG accepted; D-EV-5, D-EV-6, D-EV-8 and D-EV-9 decided.

**B.1 Entry and exit assumptions** (the existing replay rules, unchanged):
- **Decision and entry:** decision at the candle close. Entry at the next candle's open: BUY at ask, SELL at bid. A fill already beyond the stop or target is `unfilled_price_beyond_levels`.
- **Stop and target:** Phase 4's structural construction for the strategy's own structure reference and selected level.
- **Exit:** stop or target. When both are touched in one candle, the stop is taken first and flagged `ambiguous_intrabar`. A gap through the stop exits at the open; a gap through the target exits at the target.
- **Holding:** no time limit in the baseline (existing default). Trades still open at the period end are censored, counted and kept.
- **Not simulated:** sizing, margin, the daily limit and account checks. Results are in R.

**B.2 Counts (every combination, every strategy):**
- evaluated candles;
- T6 outcomes R1–R7;
- strategy status counts (`qualified`, `not_qualified`, `not_applicable`, `not_evaluable`), with reason-code frequencies;
- episodes and repeats;
- Phase 4 outcomes by check id;
- unfilled, skipped, censored (by reason) and completed trades.

**B.3 Performance metrics** (trade view; signal view in parallel). Each one is labelled gross or net:
- win rate;
- average win and average loss (R);
- expectancy (R per trade);
- profit factor (none without losses);
- cumulative R;
- maximum drawdown (R);
- longest run of consecutive losses;
- holding duration (median and distribution);
- share of `ambiguous_intrabar` exits.

R statistics are reported only with ≥ 30 completed trades (the existing frozen reporting rule). Smaller cells are "insufficient sample", with counts only.

**B.4 Breakdowns:**
- by instrument and timeframe;
- by T6 state at decision time (`trend_regime`, `volatility`, `trend_strength`; the existing vocabulary in `market_states.py`);
- by session (definition `PENDING_USER_DECISION` D-EV-9, G-9);
- by calendar year.

Every breakdown is pre-registered (no post-hoc segment selection). Small cells are flagged.

**B.5 Predictive value against null benchmarks [PROPOSED research ideas; specifications INCOMPLETE, D-EV-6].** Expectancy alone cannot show predictive value, so two controls are proposed. **Neither is specified well enough to implement or run.** The questions below must be answered first, and no rule, threshold or statistical value is fixed here.
- **N1, reverse-direction control (idea):** for each candidate, the opposite-direction trade at the same decision candle. Intended to test whether the direction carries information.
- **N2, matched random-candle control (idea):** entries at randomly chosen eligible candles, matched to the actual candidates. Intended to test whether the timing carries information.

**Open questions (all `PENDING_USER_DECISION`):**

| # | Question | Why it matters |
|---|---|---|
| NB-1 | **Reversed geometry (N1).** A candidate's stop sits beyond its own structure reference and its target at its own selected level. Reversing the direction leaves no strategy-produced structure reference or level on the other side. Where do the reversed stop and target come from? Options include mirroring the distances, or the nearest opposing structure from T5 levels. Each may give invalid or structurally inappropriate geometry, such as a target failing the shared contract or a ratio below 1:2 | Without a defined construction, N1 compares different trade shapes rather than directions |
| NB-2 | **Invalid reversed constructions.** If a reversed trade fails Phase 4's contract or 1:2 checks, is it excluded (which biases the control) or recorded as a non-trade? | Exclusion rules change the comparison set |
| NB-3 | **Matching random candles to candidates (N2).** Which candles are eligible (only candles where the strategy was evaluable, or any candle)? Matched on what: combination, period, regime state, session, volatility state? One-to-one or many-to-one? | Poor matching confounds timing with market conditions |
| NB-4 | **Structure, levels and geometry for random entries (N2).** A random candle has no strategy-produced structure reference or selected level. Is geometry borrowed from the matched candidate (its distances in ATR), or built from T5 levels at that candle? | Determines whether N2 tests timing or a different construction |
| NB-5 | **Controlling regime and exposure.** How are the market regime mix, holding time and number of simultaneous positions kept comparable between strategy and control? | Differences in exposure can mimic predictive value |
| NB-6 | **Separating predictive value from construction differences.** Which comparison isolates the effect of the strategy's selection: the same geometry with different timing, the same timing with different direction, or both? | The question RQ-EV-1 actually asks |
| NB-7 | **Reproducibility.** Seed management (one recorded seed per experiment and control), the sampling procedure, the block-bootstrap block length and resample count, and the confidence level, all recorded in the experiment record | Re-runs must give identical control samples and intervals |

**Benchmark reporting specification (the single definitive statement):**

| Element | Status |
|---|---|
| Whether any benchmark is implemented or reported | **No benchmark is implemented or reported** until NB-1 to NB-7 are resolved and approved (D-EV-6). N1 and N2 remain proposed ideas only |
| Quantity to report (once approved) | The difference in expectancy between each strategy and its approved control, on identical data and periods, gross and net (labelled) |
| Interval method | Proposed as a time-order-respecting block bootstrap. The method itself is subject to approval under D-EV-6 |
| Block length | `PENDING_USER_DECISION` (D-EV-6) |
| Resample count | `PENDING_USER_DECISION` (D-EV-6) |
| Confidence level | `PENDING_USER_DECISION` (D-EV-6) |
| Seed management | `PENDING_USER_DECISION` (D-EV-6, NB-7). Whatever is approved is recorded in the experiment record |
| Multiple-testing correction | The number of pre-registered comparisons is stated. The correction method is `PENDING_USER_DECISION` (D-EV-8) |

No numerical value, threshold or statistical procedure is fixed by this plan.

**B.6 Separating repeated evaluations:** the signal view uses episodes (§4.2). Repeats are counted, never scored again.

**B.7 M15 with H4 context (RQ-EV-7):**
- The four strategies run unchanged on M15.
- At each M15 decision, the H4 T6 states (trend regime and directional bias from closed H4 candles) are **recorded only** and used to **stratify** results ("M15 candidates whose direction agrees with, opposes, or is neutral to H4 bias").
- This answers whether H4 context separates outcomes **descriptively**. It does not implement H4 Option B, which is approved as a future direction and needs its own versioned task.
- Any finding is hypothesis-generating until confirmed on data its discovery never touched.

**Acceptance:** AC-STR-1 to AC-STR-8.

**Deferred:** any parameter or rule change; any H4 gate or caution; any claim of profitability.

### Stage C — Coordination evaluation

**Objective:** determine whether the coordinator's existing semantics improve decision quality, reduce duplicate exposure, or only reduce frequency. The semantics are fixed: no voting, no priority, conflicts never resolved, ranking by estimate and cautions, ties left unresolved.

**Prerequisites:** Stage B for the same runs (the same registered configuration).

**C.1 Comparisons:**

| Arm | Content |
|---|---|
| Independent (per strategy) | Stage B trade view, for each strategy |
| Independent union (descriptive) | All episodes of all strategies, duplicates counted once. Not a tradable system: it shows what exists before coordination |
| Coordinated system | Only `CANDIDATE_FOR_PHASE4_REVIEW` preferred candidates, through Phase 4, with one position per combination |

**C.2 Coordinator outcome table:** the frequency of every final state per combination. The frequency of agreement (≥ 2 same-direction candidates), conflict, duplicates, overlap deferrals, ties and below-minimum.

**C.3 Counterfactual of removed candidates [PROPOSED]:**
- Every candidate the coordinator did not prefer (deferred, tied, in conflict or below the minimum) is simulated **separately**, with the same rules, as a counterfactual. This never feeds back into the system arm.
- Coordination improves quality only if the removed candidates' outcomes are worse than the kept ones'. If they are equal, coordination mainly reduces frequency, which may still reduce correlated exposure.
- The exposure figure is the number of candles with more than one simultaneous same-direction position in the union, compared with the system.

**C.4 `NO_CANDIDATE` and `NO_TRADE`** are reported as outcomes in their own right: their frequency, and what the market did afterwards (the N2-style forward return over a bounded horizon, descriptive only).

**C.5 Regimes:** the C.1–C.3 comparisons, stratified by T6 state at decision time (pre-registered).

**Acceptance:** AC-CO-1 to AC-CO-6.

**Deferred:** any change to the coordinator (for example the D-ORCH-1 question or RQ-X-2), which needs its own decision and version.

### Stage D — Transaction-cost sensitivity

**Objective:** show how B and C results change with costs, keeping observed and assumed costs strictly apart.

**D.1 Cost components:**

| Component | Source today | Grade |
|---|---|---|
| Spread | Bar `spread_points` from the export (observed, bar-level; U-3) | LOW |
| Commission | None. Needs a broker document for the exact account type (U-2, Tracker D15) | NONE |
| Slippage | None. Needs real fills (U-5) | NONE (assumption only) |
| Swap | None. Needs broker terms; computed with `cost_evidence.rollover_charges` over a bounded holding window | NONE |
| Entry and exit execution | Next open; stop and target as limit-equivalent levels (existing rules) | Rule, not evidence |

**D.2 Scenarios [PROPOSED; all values `PENDING_USER_DECISION` D-EV-7, linked to RQ-G-3, Tracker D15 and Tracker D16]:**

| Scenario | Spread | Commission | Slippage | Swap |
|---|---|---|---|---|
| Optimistic | Observed bar spread | Lowest documented for the account type, else `PENDING` | 0 at entry and exit (labelled) | Documented, else excluded and labelled |
| Baseline | Observed bar spread × `PENDING` multiplier, or a documented typical value | Documented | `PENDING` per side | Documented |
| Stressed | `PENDING` (e.g. a high percentile of observed bar spreads by session) | Documented × `PENDING` | `PENDING` (larger; also on stop exits) | Documented |

**D.3 Scenario-free measure [PROPOSED]:** the **break-even cost per trade in R**, the cost at which net expectancy reaches zero, reported for each strategy and the system. It needs no cost assumption and makes the sensitivity visible.

**D.4 Reporting rules:**
- Every metric is labelled `gross` or `net (scenario X, evidence grades …)`.
- Observed components are marked as observed, and assumptions as assumptions.
- Net figures use `costs.research.cost_aware_view` [EXISTS]. It returns `NET_UNAVAILABLE_COSTS_INCOMPLETE` when any component is missing, and that status is reported as it is.
- Phase 4's net 1:2 gate is applied per scenario: candidates feasible gross but infeasible net are counted (see D.6 for the three feasibility outcomes).

**D.5 Spread and execution-cost accounting specification [REQUIRED before Stage D results; D-EV-19].**

**How the replay handles spread today [EXISTS]:**
- It applies **one constant assumed spread** (`ExperimentConfig` cost assumption `spread`, or `--spread`) to its fills.
- BUY fills at the ask (open + spread) and SELL at the bid (open).
- Exits trigger on the closing side: BUY on bid bars, SELL on ask = bid + spread.
- With no spread given, it uses zero and labels the result cost-incomplete.
- The per-candle `spread_points` in the dataset are carried through but **not used** by the simulation (replay framework doc §10 limitation 2).

**How the cost calculator handles spread today [EXISTS]:**
- The research calculator (`costs/`) prices `entry_spread` and `exit_spread` as separate components.
- `research.request_for_replay_trade` takes the replay's fill and exit prices.

**The consequence:** if the replay's fills already include a spread and the calculator adds spread again, the **spread is counted twice**. The specification below must prevent this.

**The specification must resolve** (all `PENDING_USER_DECISION` unless marked existing):

| # | Question |
|---|---|
| SA-1 | **Ask reconstruction.** How historical ask prices are reconstructed from bid bars: a constant assumed spread (existing), or the candle's own `spread_points`, converted to price with the instrument's point size? Which candle's value is used at a fill? The entry candle's (known only after it opens), or the decision candle's (known at the decision)? |
| SA-2 | **Spread at entry and exit.** Which observation is used at entry, at stop exits, at target exits and at time or period-end exits? |
| SA-3 | **Single place of accounting.** Is the spread embedded in the simulated fills (and then excluded from the calculator's components), or are fills at bid and the spread added only by the calculator? Exactly one of these, recorded in the experiment record |
| SA-4 | **Double-count guard.** A check, specified in the replay extension (ENG) and tested, that a trade's spread appears in exactly one place (AC-COST-6) |
| SA-5 | **Stop and target fills under OHLC.** Bars do not reveal intrabar prices. The existing rules stand: stop and target are filled at the level; a gap through the stop fills at the open; a gap through the target fills at the target (no favourable gap); both touched means stop first. The specification must state how spread and slippage apply to these level fills (for example whether a stop fill on the ask side includes the spread at that moment, and which spread value) |
| SA-6 | **Observed versus assumed.** Every cost component is tagged `observed` (with source and grade) or `assumed` (with the scenario id). Bar spreads stay **LOW** grade: they are bar-level observations, not verified execution costs, and their exact meaning on this server is unknown (U-3). Historical bar spreads are never presented as verified costs |

**D.6 Three feasibility outcomes (separate, never merged) [PROPOSED; D-EV-20].**

| Outcome | Question it answers | Basis | Existing status |
|---|---|---|---|
| **Gross feasibility** | Does the construction pass the gross structural and reward-to-risk checks (shared target contract, stop and target direction, gross ≥ 1:2)? | Phase 4's own construction and checks; spread per SA-3 | `gross_feasible_costs_unknown` (replay `assessment.py`) |
| **Scenario-net feasibility** | Does it pass the net 1:2 check under a **named, fully specified research cost scenario** (optimistic, baseline or stressed)? | The scenario's stated values; each component tagged observed or assumed | `net_feasible_under_assumptions` when all four replay cost assumptions are given. It must carry the scenario id. Never called "verified" |
| **Verified-net feasibility** | Does it pass using **sufficiently verified broker cost evidence**? | Cost evidence meeting an approved minimum grade per component (`PENDING_USER_DECISION`, D-EV-20; requires Tracker D15 evidence) | **None today:** no verified evidence exists, and production `COST_TERMS` is empty |

**How scenario-net results are produced without touching production:**
- Research scenarios are supplied **offline**: either as replay `ExperimentConfig` cost assumptions (recorded in the configuration fingerprint), or as estimates passed to `costs.research.cost_aware_view`.
- Neither path reads or writes production `COST_TERMS` or the cost-policy registry. Both are inert with respect to Phase 4's live cost gate (cost module doc §14, §17).
- **Incomplete costs:**
  - A missing component makes the result `NET_UNAVAILABLE_COSTS_INCOMPLETE` (or `COSTS_NOT_SUPPLIED`). It is never treated as zero and never reported as verified.
  - The production cost gate keeps returning `UNVERIFIED` while `COST_TERMS` is empty. No research result changes that.
  - A scenario-net pass never implies a verified-net pass.

**Acceptance:** AC-COST-1 to AC-COST-8.

**Deferred:** populating real cost evidence (Tracker D15); changing production `COST_TERMS` (Tracker D16).

### Stage E (confirmatory part) — Out-of-sample validation

**Objective:** one pre-registered, claimed out-of-sample run per combination, covering all four strategies and the coordinator, reported with Stages B–D's metrics.

**Steps:**
1. Complete the §5.E.3 sequence: exploratory research done, decisions resolved, datasets and capabilities ready. Then freeze the analysis plan (metrics, breakdowns, benchmarks, scenarios, accounting specification and decision rules) and record its hash in the experiment record.
2. Register (canonical registry, identity v3).
3. Claim and run once.
4. Report everything, including insufficient-sample cells and negative results.
5. Account for **every** pre-registered instrument/timeframe/period combination (AC-OOS-7), exactly once, as one of:
   1. **included and evaluated**;
   2. **unavailable or ineligible**, with the recorded reason and supporting evidence (for example the coverage report or the data-quality verdict);
   3. **interrupted or failed**, with the recorded reason and supporting evidence (for example the run log and the registry claim record).

   No combination may be silently dropped, substituted (for example another symbol or timeframe), shortened, or presented as evaluated when it was not.

A failed or interrupted run is reported. Re-running needs your explicit decision and is labelled as such. The registry has no override, by design.

**Acceptance:** AC-OOS-1 to AC-OOS-7.

### Stage F — Future ML meta-filter (design only)

**Objective:** test whether a model that can only **remove** baseline candidates improves results after costs. This matches the roadmap's "ML as veto-only" (Phase 6): it can only block, never create or enlarge, and with ML off the deterministic baseline is unchanged.

**Prerequisites:**
- Stage B baseline measured;
- E.2 walk-forward design fixed;
- D-EV-12 (dependency approval; none exists today, G-7);
- Tracker D11 (datasets).

No model is chosen here; the project documentation specifies none.

**F.1 Samples and labels:**
- **Samples:** opportunity episodes (first qualified candle), not every candle and not every repeat. This avoids leakage between repeated signals.
- **Label:** the outcome of the episode's simulated trade within the bounded horizon H (win/loss, or R).
- **Features:** only decision-time evidence. These are the frozen feature contract v1 outputs and the strategy's own evidence and cautions at T. Nothing computed after T.

**F.2 Validation:**
- purged, embargoed walk-forward inside development (E.2);
- the final comparison is on data never used for selection;
- hyperparameters chosen inside training windows only;
- calibration fitted on training data only.

**F.3 Class balance:** the natural class balance is kept in every validation and test set. Any re-weighting is training-only and recorded. Sample minimums per strategy are `PENDING_USER_DECISION`.

**F.4 Comparison (same windows, same costs):**
- baseline compared with filtered: expectancy, profit factor and drawdown, gross and net;
- retention and rejection rates;
- calibration (reliability) of predicted probabilities;
- stability across instruments and periods;
- a block-bootstrap interval on the difference.

**Acceptance:** AC-ML-1 to AC-ML-8.

**Deferred:** everything; implementation is roadmap Phase 6, after D-EV-15.

### Stage G — Future news/context veto (design only)

**Objective:** test whether a veto-only layer improves decisions. It can only veto (or WAIT, per roadmap Phase 5); it cannot create opportunities or override risk controls.

**Prerequisites:**
- a licensed, **point-in-time** historical calendar (U-4, D-EV-13): event time, currency, impact and the time the information was available, with revisions;
- Stage B baseline;
- the veto rule pre-registered (window sizes `PENDING_USER_DECISION`).

The existing calendar client reads the current week only and is disabled pending permission.

**G.1 Measures:**
- **Vetoed-set outcomes** (counterfactual simulation of vetoed candidates) against retained ones: does the veto remove worse-than-average opportunities?
- **False-veto rate:** vetoed candidates that would have reached the target.
- **Added value** beyond the baseline (and beyond the ML filter, if F exists): the difference in expectancy, net, with intervals.
- **Unavailable or delayed data:**
  - simulate missing and late calendar data;
  - under the roadmap's rule ("missing calendar data fails closed") measure how many opportunities fail closed for availability reasons alone.

**Acceptance:** AC-NV-1 to AC-NV-6.

**Deferred:** any calendar or news retrieval; implementation (roadmap Phase 5 calendar tasks).

### Stage H — Controlled demo comparison (design only)

**Objective:** compare historical expectations with later controlled observations.

**Prerequisites:**
- a separately approved observation source:
  - (a) forward shadow (Tracker SCHED; currently trend continuation only);
  - (b) your manual trades in the P5.2 logbook (`MANUAL_UNVERIFIED`);
  - (c) a future demo path (roadmap Phases 11–12; execution stays disabled until separately authorised).
- No MT5 connection is made by this plan.

**H.1 Matched record per signal:**
- decision timestamp; strategy ids and versions; parameter set; feature contract version;
- **expected** entry (next open in simulation), stop and target, compared with **observed** quote, fill and exit;
- spread at the signal (snapshot ask − bid) compared with the scenario assumption;
- slippage (fill − expected);
- missed or delayed opportunities: shadow `skipped`/`missed` windows with their recorded reasons;
- Phase 4 rejection reasons;
- the simulated outcome against the observed outcome.

**H.2 Analysis:**
- the distribution of each difference;
- the share of observed outcomes that diverge from the simulation and why (spread, slippage, latency, data difference);
- frequency comparison (C-F3: material divergence is reported, not tuned away).

**Acceptance:** AC-DEMO-1 to AC-DEMO-6.

**Deferred:** everything operational.

---

## 6. Acceptance criteria

All criteria below are **research-validity** criteria. None states that a strategy is successful. Profitability or "value" thresholds are `PENDING_USER_DECISION` (D-EV-16). Until they are set, results are reported descriptively, with intervals.

### 6.1 Data quality (AC-DQ)

| Id | Criterion |
|---|---|
| AC-DQ-1 | Every dataset passes `validate_candles` **unrepaired**. Validation JSON stored |
| AC-DQ-2 | Server-time to UTC conversion verified per export (rollover spread pattern and weekly boundaries); verdict recorded |
| AC-DQ-3 | Every exclusion and flag listed, counted and hashed. No silent drop or fill |
| AC-DQ-4 | Gap-caused R1 share computed per period; above 5% flagged `data-quality-limited` (frozen rule) |
| AC-DQ-5 | Full pre-registered coverage for every combination in a confirmatory run. Otherwise that combination is reported unavailable or ineligible, with its reason and evidence (AC-OOS-7). Periods are never shortened at the end, and no combination is substituted |
| AC-DQ-6 | Provenance chain complete: source SHA-256 → converter fingerprint → dataset fingerprint → acceptance decision hash |
| AC-DQ-7 | H4 context completeness for M15: every M15 decision has a complete H4 window, or the decision is recorded `not_evaluable` for context purposes (never imputed) |

### 6.2 Backtest-engine correctness (AC-ENG)

| Id | Criterion |
|---|---|
| AC-ENG-1 | Suite and coordination outputs in replay are **byte-identical** to the live path for the same window (equivalence tests, every strategy, both directions) |
| AC-ENG-2 | Per-strategy Phase 4 construction equals `risk_engine` (entry, stop, target, ratio, rejection ids) for every strategy, as the existing TC equivalence tests do |
| AC-ENG-3 | Prefix invariance: decisions unchanged when later candles are removed or altered (M15 and H4 context included) |
| AC-ENG-4 | Determinism: byte-identical results on repeat |
| AC-ENG-5 | No candle closing after `end_utc` is read. The exploratory guard holds for M15 |
| AC-ENG-6 | Episode grouping and duplicate counting implement the approved §4.5 identity rules (D-EV-5) and are tested on synthetic cases, including adjacent, interrupted and level-changing episodes |
| AC-ENG-7 | One registered run evaluates all four strategies and the coordinator. The implementation fingerprint covers `strategy_coordination.py` (D-EV-17), and the coordinator's hash is recorded in the experiment record. **Mandatory before any confirmatory registration** |
| AC-ENG-8 | Complete, successful full-suite runs on **both** Python 3.11 and Python 3.13 (C-18), with no assertion weakened and no test skipped to pass. Isolated re-runs are diagnostic only and cannot satisfy this criterion. Earlier failed full runs stay in the evidence as failures (§1.6) |
| AC-ENG-9 | Independent review of the extension before any confirmatory run |

### 6.3 Strategy evaluation (AC-STR)

| Id | Criterion |
|---|---|
| AC-STR-1 | Strategy versions and parameter sets in the record equal the code. No change during the experiment |
| AC-STR-2 | Every evaluation is counted in the funnel. Counts reconcile from evaluations to completed trades with zero unexplained loss |
| AC-STR-3 | Every §5.B.3 metric reported with its sample size and gross/net label. Cells under 30 completed trades reported as insufficient sample |
| AC-STR-4 | Null benchmarks reported beside each strategy, with intervals, **only once their specifications (§5.B.5 NB-1 to NB-7) are approved** (D-EV-6). Until then, no benchmark comparison is reported |
| AC-STR-5 | Breakdowns exactly as pre-registered. Unregistered segments are labelled exploratory |
| AC-STR-6 | Censored, unfilled and ambiguous outcomes reported, never dropped |
| AC-STR-7 | The M15/H4 analysis is labelled descriptive. No H4 gate is implied |
| AC-STR-8 | Results describe the dataset and configuration only (the existing replay disclaimer) |

### 6.4 Coordination (AC-CO)

| Id | Criterion |
|---|---|
| AC-CO-1 | Coordinator semantics unchanged (code hash equals the registered fingerprint) |
| AC-CO-2 | Every final state counted. Agreement, conflict, duplicate, overlap and tie frequencies reported |
| AC-CO-3 | Counterfactual outcomes of removed candidates reported separately from the system arm |
| AC-CO-4 | Duplicates counted once in combined figures, with attribution to both strategies |
| AC-CO-5 | Correlated-exposure measure reported for union compared with system |
| AC-CO-6 | No voting, priority or new ranking introduced in analysis (all comparisons are between existing arms) |

### 6.5 Costs (AC-COST)

| Id | Criterion |
|---|---|
| AC-COST-1 | Every figure labelled gross or net with scenario id and evidence grades |
| AC-COST-2 | Observed and assumed components separated in every table |
| AC-COST-3 | Three scenarios reported, with values recorded before the run |
| AC-COST-4 | Break-even cost per trade (R) reported |
| AC-COST-5 | Incomplete costs give `NET_UNAVAILABLE_COSTS_INCOMPLETE`, never zero |
| AC-COST-6 | Each trade's spread is accounted in exactly one place (fills or calculator, per SA-3), verified by a tested double-count guard |
| AC-COST-7 | Gross, scenario-net and verified-net feasibility are reported as separate outcomes. A scenario-net result is never labelled verified |
| AC-COST-8 | No research run reads or writes production `COST_TERMS` or the cost-policy registry. Bar spreads are reported at LOW grade |

### 6.6 Out-of-sample (AC-OOS)

| Id | Criterion |
|---|---|
| AC-OOS-1 | Analysis plan hash recorded before registration, after the §5.E.3 sequence steps 1–4 are complete |
| AC-OOS-2 | One claimed run per combination. Registry records listed in the report (including any superseded registrations) |
| AC-OOS-3 | No parameter selected on out-of-sample data |
| AC-OOS-4 | Development and out-of-sample results reported separately |
| AC-OOS-5 | Walk-forward studies document purge and embargo with H stated |
| AC-OOS-6 | Results reproducible from the stored dataset, configuration and code fingerprint (including the coordinator, AC-ENG-7) |
| AC-OOS-7 | Every pre-registered instrument/timeframe/period combination accounted for exactly once: included and evaluated; unavailable or ineligible; or interrupted or failed. The last two carry a recorded reason and supporting evidence. None silently dropped, substituted, shortened or shown as evaluated when it was not. The one-time claim rules are unchanged |

### 6.7 ML experiment (AC-ML)

| Id | Criterion |
|---|---|
| AC-ML-1 | Objective, label, horizon and success metrics fixed before any training |
| AC-ML-2 | Leakage tests: features use only information at or before T (prefix-invariance style); labels end at T + H |
| AC-ML-3 | Purged, embargoed walk-forward. No random shuffling as the primary method |
| AC-ML-4 | Natural class balance in every evaluation set |
| AC-ML-5 | Veto-only verified: filtered set ⊆ baseline set; with ML off, outputs byte-identical to baseline |
| AC-ML-6 | Calibration reported (reliability), fitted on training data only |
| AC-ML-7 | Comparison on identical windows, gross and net, with retention rate and intervals |
| AC-ML-8 | Model, data and code versions linked. A rerun reproduces the metrics with recorded seeds |

### 6.8 News-veto experiment (AC-NV)

| Id | Criterion |
|---|---|
| AC-NV-1 | Point-in-time data only: each event is used only after its availability time |
| AC-NV-2 | Veto-only: never creates, enlarges or re-ranks. Risk controls unchanged |
| AC-NV-3 | Vetoed-set counterfactual and false-veto rate reported |
| AC-NV-4 | Missing and delayed data scenarios reported. Fail-closed cost measured |
| AC-NV-5 | Added value reported against the baseline (and against the ML filter if present), net, with intervals |
| AC-NV-6 | Veto rule and window sizes pre-registered |

### 6.9 Demo comparison (AC-DEMO)

| Id | Criterion |
|---|---|
| AC-DEMO-1 | Every observed signal matched to its simulated counterpart by decision time and version identities |
| AC-DEMO-2 | Expected and observed entry, spread and slippage reported per signal |
| AC-DEMO-3 | Missed and delayed opportunities counted, with recorded reasons |
| AC-DEMO-4 | Divergences reported, not tuned away (C-F3) |
| AC-DEMO-5 | Execution remains disabled unless separately authorised. No order is placed by research tooling |
| AC-DEMO-6 | Minimum forward period and sample: `PENDING_USER_DECISION` (RQ-G-2) |

---

## 7. Experiment record [PROPOSED]

**Where it builds on what exists:**
- It **extends** the existing replay registration identity (`replay_registry`, identity v3) and result envelope. It does not replace them.
- It is stored with the reports **outside** the project and `data/` (`C:\Users\thato\JohannaResearch\…`), as JSON plus a Markdown report.
- No journal schema, production record or database is touched.

```json
{
  "record_version": 1,
  "experiment_id": "<registry experiment_id (identity v3)>",
  "created_utc": "YYYY-MM-DDTHH:MM:SSZ",
  "research_questions": ["RQ-EV-2", "RQ-EV-3"],
  "role": "exploratory | development | out_of_sample | walk_forward_study",
  "analysis_plan_sha256": "<hash of the frozen analysis plan, before registration>",
  "dataset": {"id": "EURUSDc_H1_baseline_v1_c2_d51acdd392a6", "fingerprint": "sha256:…",
              "source_file_sha256": "…", "acceptance_decision_sha256": "…", "exclusions_sha256": "…"},
  "instruments": [{"broker_symbol": "EURUSDc", "price_family": "EURUSD", "digits": 5, "tick_size": 0.00001}],
  "timeframes": {"analysis": "M15", "context": "H4"},
  "period": {"start_utc": "…", "end_utc": "…", "semantics": "decision-time, start inclusive, end exclusive"},
  "strategies": {"trend_continuation": 2, "breakout_retest": 1, "range_reversal": 3, "liquidity_sweep_reversal": 1},
  "parameter_set": "strategies-provisional-2026-11-21 (PROVISIONAL_UNVALIDATED); TC DecisionParameters defaults (experimental)",
  "feature_contract": {"version": "v1 (FROZEN 2026-12-03)", "module_hashes_sha256": "<04_hashes/contract_v1_modules.sha256>"},
  "coordinator": {"module_sha256": "…", "covered_by_implementation_fingerprint": true},
  "risk_configuration": {"risk_engine_version": 7, "risk_policy": "<RISK_POLICY values, read-only>"},
  "cost_assumptions": {"scenario": "gross | optimistic | baseline | stressed", "components": {"spread": {"value": "…", "source": "observed_bar | assumed", "grade": "LOW"}}},
  "entry_exit_assumptions": {"entry": "next open, ask/bid", "ambiguous": "stop first", "holding": "unbounded | H candles", "overlap": "per strategy | system"},
  "validation_methodology": {"design": "single claimed OOS | anchored walk-forward", "purge_candles": null, "embargo_candles": null},
  "software": {"python": "3.13.3", "replay_version": 2, "implementation_fingerprint": "sha256:…", "dependencies": {"pyarrow": "…", "tzdata": "…"}},
  "metrics": {"views": ["signal", "trade", "system"], "gross": {}, "net": {}, "benchmarks": {}},
  "limitations": ["…"],
  "results_ref": "<result JSON path and sha256>",
  "reviewer_decision": {"status": "PENDING | ACCEPTED | REJECTED", "reviewer": "", "date": "", "notes": ""}
}
```

---

## 8. Research risks

| Risk | Impact | Mitigation | Evidence needed |
|---|---|---|---|
| Lookahead bias | Inflated results | Own window per decision; closed `tick_observed` candles only; `levels_at` and `context_at`; prefix-invariance tests [EXISTS]; H4 context from closed H4 candles only [PROPOSED] | AC-ENG-3, AC-ML-2 |
| Survivorship and selection bias | Results unrepresentative | Instruments fixed in advance (the existing three); every combination in scope reported, including unavailable ones; no post-hoc instrument or segment choice | AC-DQ-5, AC-STR-5 |
| Data leakage (development to out-of-sample) | Out-of-sample not independent | Period planner; exploratory guard; claimed-run lock [EXISTS]; purge and embargo in walk-forward [PROPOSED] | AC-ENG-5, AC-OOS-5 |
| Overfitting | Non-reproducible "edge" | Baseline uses unchanged parameters; selection only on development; confirmation on untouched data; versioning | AC-OOS-3, AC-STR-1 |
| Insufficient sample size | Inconclusive or misleading statistics | ≥ 30 reporting rule [EXISTS]; minimums for conclusions `PENDING` (RQ-G-1); intervals always reported | AC-STR-3 |
| Regime dependence | Results valid only in one regime | Pre-registered regime breakdowns; per-year breakdown | AC-STR-5, C.5 |
| Transaction-cost underestimation | False positive net results | Three scenarios plus break-even cost; unknown is never zero | AC-COST-1 to AC-COST-5 |
| Spread and slippage modelling errors | Bias in net R, especially on short timeframes (M15) | Bar spreads graded LOW; stressed scenario; later demo comparison (Stage H) | AC-COST-2, AC-DEMO-2 |
| Cost double-counting (spread in fills and in the calculator) | Understated net results | Accounting specification SA-1 to SA-6; double-count guard | AC-COST-6 |
| Mislabelled feasibility (scenario shown as verified) | False confidence in net viability | Three separate feasibility outcomes | AC-COST-7 |
| Benchmark construction bias | Spurious "predictive value" from geometry or exposure differences | Benchmarks not run until NB-1 to NB-7 are approved | AC-STR-4 |
| Development findings tuned into the "baseline" | Out-of-sample no longer untouched | Option (b) sequence; any change is a new version | AC-OOS-1, AC-OOS-3 |
| Duplicate opportunity counting | Inflated frequency and false significance | Episode view; duplicates counted once | AC-ENG-6, AC-CO-4 |
| Strategy overlap | Correlated exposure mistaken for diversification | Union-versus-system exposure measure | AC-CO-5 |
| Unrealistic execution assumptions | Optimistic fills | Next-open fills; stop-first ambiguity; adverse gap rules [EXISTS]; demo comparison later | AC-ENG-2, AC-DEMO-2 |
| Parameter instability | Results hinge on provisional values | No tuning in the baseline; any sensitivity study is a labelled walk-forward study, never the baseline | AC-OOS-3 |
| Multiple-testing bias | Spurious "significant" segments | Count of pre-registered comparisons stated; correction method `PENDING` | AC-STR-5 |
| Historical-to-demo distribution shift | Backtest not predictive of live behaviour | Stage H matched records; frequency comparison (C-F3) | AC-DEMO-1 to AC-DEMO-4 |
| Server-time and session-boundary errors | Wrong candles, wrong rollover costs | Per-export reassessment; flagged weeks retained with flags | AC-DQ-2 |
| Wilder ATR seed dependence (L-P2) | Small differences at window start | Window pinned at 661 (contract C-WINDOW-2); converged-ATR rule (H-3) | Contract v1 |

---

## 9. Staged roadmap (dependency order; no dates)

This plan does **not** bypass Phase 3. Phase 3 Day 1 (orchestration) awaits your review, and the strategies' Phase 3 work may still change versions. Confirmatory runs (S6) should use the versions Phase 3 accepts. Exploratory work (S2) may run on current versions, labelled as such.

| Step | Objective | Prerequisites | Deliverables | Evidence / acceptance | Deferred |
|---|---|---|---|---|---|
| **S0** | Accept this plan | Your review | Plan and register accepted, or amended | D-EV-1 | Everything below |
| **S1** | Data readiness (Stage A) | S0; D-EV-2, Tracker DATA, Tracker D11 | Exports (by you), conversions, validation JSON, server-time reassessments, acceptance verdicts per combination | AC-DQ-1 to AC-DQ-7 | Registration, replay |
| **S2** | Protocol fixed (Stage E protocol part) | S0; Tracker D12, D-EV-3, D-EV-4, D-EV-8, D-EV-10 | Accepted protocol v2 (four strategies, M15/H4 periods, out-of-sample usage rule, walk-forward rules) | Protocol accepted and hashed | Results |
| **S3** | Replay extension (ENG) | S0; D-EV-11, D-EV-5, D-EV-17, D-EV-19; Phase 3 Day 1 reviewed by you; Phase 3 versions settled or explicitly frozen for research. Acceptance requires AC-ENG-7 (coordinator fingerprinted) and AC-ENG-8 (complete, successful full runs on Python 3.11 and 3.13; isolated re-runs do not count; §1.6) | Extended replay, tests, independent review | AC-ENG-1 to AC-ENG-9 | Running on real data |
| **S4** | Exploratory development-period runs | S1 (exploratory-ready), S2, S3; registration approval (Tracker D11) | Funnel and mechanics reports; no performance claims | AC-STR-2, AC-STR-6, AC-DQ-4 | Out-of-sample |
| **S5** | Analysis plan frozen | S4 complete; D-EV-6, D-EV-7, D-EV-8, D-EV-9, D-EV-10, D-EV-16, D-EV-20 (D-EV-5, D-EV-17 and D-EV-19 already decided before S3); the coordinator's implementation fingerprint recorded (AC-ENG-7) | Frozen analysis plan (metrics, benchmarks, scenarios, breakdowns), hashed | AC-OOS-1 | — |
| **S6** | Confirmatory out-of-sample (Stages B, C, D, E) | S5; S1 confirmatory-ready for every combination; S3 accepted; claim approval (§5.E.3 sequence step 5) | Per-strategy, coordination and cost-sensitivity reports, plus a **combination accounting table**: every pre-registered instrument/timeframe/period combination listed exactly once as (1) included and evaluated, (2) unavailable or ineligible, or (3) interrupted or failed. Categories 2 and 3 carry a recorded reason and supporting evidence | AC-STR, AC-CO, AC-COST, AC-OOS (including AC-OOS-7), AC-DQ-5 | Any tuning; dropping, substituting or shortening a combination |
| **S7** | ML meta-filter study (Stage F) | S6; D-EV-12, D-EV-15 | ML design, then study | AC-ML-1 to AC-ML-8 | Production integration |
| **S8** | News-veto study (Stage G) | S6; D-EV-13 | Calendar source, veto study | AC-NV-1 to AC-NV-6 | Production integration |
| **S9** | Demo comparison (Stage H) | S6; D-EV-14; Tracker SCHED and/or demo authorisation | Matched-record comparison | AC-DEMO-1 to AC-DEMO-6 | Execution |

**Mapping to the roadmap tracker:**

| Plan step | Tracker phase | Relation |
|---|---|---|
| S1, S2, S6 | Phase 10 (Historical validation) | Phase 10 tasks ("Data coverage and approvals review", "Validate <strategy>", "Compare by instrument, timeframe and regime") are where S1, S2 and S6 run |
| S7 | Phase 6 (ML and time-series validation) | Phase 6 tasks match Stage F, but its model comparison needs S6 first (N-2, D-EV-15) |
| S8 | Phase 5 (Calendar and event risk) | Phase 5 builds the veto. S8 evaluates it |
| D (costs) | Phase 7 (Cost and risk intelligence) | Its Tracker D15 and Tracker D16 decisions feed D-EV-7 |
| S9 | Phases 11–12 | Simulation and disabled-execution engineering |
| S3 | Not in the tracker | A prerequisite to schedule, recommended before Phase 10 |

---

## 10. Decisions requiring your approval

| Id | Decision | Recommendation (yours to accept or change) |
|---|---|---|
| D-EV-1 | Accept this plan and register (or amend) | **ACCEPTED (2026-12-03), as documents only.** No other decision follows from it (register §8) |
| D-EV-2 | Data scope: the three cent symbols × M15 and H4 (plus H1/D1 under the existing protocol); exports by you (Tracker DATA, Tracker D11) | Start with EURUSDc M15 + H4 to test depth (U-1), then extend |
| D-EV-3 | Periods for M15 (and acceptance of the frozen H1/H4/D1 periods: Tracker D12, protocol D4b) | Same calendar boundaries where depth allows |
| D-EV-4 | When to claim the out-of-sample run (E.3 (a) or (b)) | **(b)**, with the mandatory five-step sequence of §5.E.3. One claim per combination covering all four strategies and the coordinator. No override |
| D-EV-5 | Opportunity-episode identity rules (§4.5, E-1 to E-7) | Concept retained. Every identity rule unresolved; decide before ENG |
| D-EV-6 | Null benchmark specifications (§5.B.5, NB-1 to NB-7): reversed geometry, matching, controls, reproducibility, bootstrap block length, confidence level | N1 and N2 retained as ideas only. Specifications incomplete; nothing reported until approved |
| D-EV-7 | Cost scenario values (with Tracker D15, Tracker D16, RQ-G-3) | Values yours. Break-even cost always reported |
| D-EV-8 | Walk-forward window lengths and step; multiple-testing correction; minimum samples (RQ-G-1) | Values yours |
| D-EV-9 | Session definition for breakdowns (G-9) | Values yours |
| D-EV-10 | Label horizon H for selection studies (with M15 D4) | Values yours |
| D-EV-11 | Approve the replay extension (ENG) as a separate implementation task | Approve after Phase 3 versions settle |
| D-EV-12 | ML dependency and model family (later) | Decide in Phase 6 |
| D-EV-13 | Historical point-in-time calendar source and its licence | Decide before Phase 5 evaluation |
| D-EV-14 | Demo-comparison observation source (shadow, manual logbook, future demo path) | Decide before Phase 11 |
| D-EV-15 | Roadmap order: the ML comparison (Phase 6) needs the historical baseline (Phase 10) | Run Phase 6 design tasks, but its comparison after S6 |
| D-EV-16 | Whether, and how, to define "value" thresholds (for example minimum net expectancy with interval) | Until set: descriptive reporting only |
| D-EV-17 | Include `strategy_coordination.py` in the implementation fingerprint and record the coordinator's hash in the experiment record | A **mandatory prerequisite for confirmatory replay** (S3 acceptance, S5, S6; AC-ENG-7). How and when is your decision; no confirmatory registration until it is done |
| D-EV-18 | Reconcile the stale BR/RR/LS parameter table in `JOHANNA_STRATEGY_RESEARCH_REGISTER.md` §1 against the existing `strategy_params` source (N-1) | **Documentation-only reconciliation.** It must not change strategy implementation, parameter values, strategy versions, the frozen feature contract or risk policy |
| D-EV-19 | Spread and execution-cost accounting specification (§5.D.5, SA-1 to SA-6) | Decide before ENG. Spread accounted in exactly one place |
| D-EV-20 | Minimum evidence grade per cost component for verified-net feasibility (§5.D.6) | Values yours. Needs Tracker D15 evidence |
| D-EV-21 | Phase 3 Day 1 regression follow-up: whether to run diagnostic isolated re-runs of the two failed browser tests, and when to run new complete full regressions on Python 3.11 and 3.13 (§1.6) | Isolated re-runs are diagnostic only and cannot satisfy AC-ENG-8. The original failures stay in the evidence. Phase 3 Day 1 remains pending your review, and no Phase 3 Day 2 work is authorised |

Existing tracker approvals this plan depends on (all PENDING in tracker v21; none decided here): **Tracker D11** (dataset registration and replay), **Tracker D12** (validation protocol), **Tracker DATA** (remaining data), **Tracker D15** (cost evidence collection), **Tracker D16** (cost-system integration), **Tracker SCHED** (scheduler activation), **Tracker STRAT** (strategy parameter decisions).

---

## 11. Limitations of this plan

- It is a design. Every [PROPOSED] element needs implementation and its own acceptance.
- M15 history depth (U-1) may force shorter M15 periods. That is a finding to report, not a reason to change the out-of-sample rules.
- OHLC bars cannot resolve intrabar order. The conservative stop-first rule may understate results, especially on M15.
- Bar spreads are LOW-grade evidence. Net results remain scenario-dependent until Tracker D15 evidence exists.
- Strategies 2–4 run on provisional parameters. Results describe those values, not the strategies' ideas in general.
- Nothing here measures account-level effects (sizing, margin, daily limit), which need a live account.

**Safety:** this task changed documentation only.
- Execution remains **DISABLED** and the shadow scheduler **OFF**.
- No MT5 or broker contact, no data collection or registration, no replay or backtest.
- No production journal or database access, no Git, and no restart or deployment.
