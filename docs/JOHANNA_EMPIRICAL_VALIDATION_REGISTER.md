# Johanna — Empirical Validation Register

**Created:** 2026-12-03 · **Type:** living register (documentation only)
**Status: ACCEPTED AS A DOCUMENT ONLY (D-EV-1, 2026-12-03).** D-EV-1 accepted. D-EV-2 to D-EV-21 and all Tracker approvals remain pending. No data collection, data registration, replay, backtesting, out-of-sample claim, or implementation is authorised by this acceptance.

*Previous status (kept for the record): PROPOSED — awaiting user acceptance*, together with `docs/JOHANNA_EMPIRICAL_VALIDATION_PLAN.md` (the methodology; section numbers below refer to it).

**Amendment 1 (2026-12-03):** reconciled with the plan's methodological amendments. Changes:
- D-EV-4 now recommends (b);
- D-EV-5 and D-EV-6 marked unresolved specifications;
- spread accounting and the three feasibility outcomes added (D-EV-19, D-EV-20);
- the Phase 3 Day 1 regression follow-up added (D-EV-21);
- new risks R-17 to R-20 and criteria AC-COST-6 to AC-COST-8.

No decision is approved.

**Amendment 2 (2026-12-03):** reconciled with the plan's final amendments. Changes:
- decision-ID namespaces (below);
- the coordinator fingerprint (D-EV-17) as a mandatory prerequisite for confirmatory replay;
- a consistent regression gate (AC-ENG-8, D-EV-21, S3, G-14);
- D-EV-18 clarified as documentation-only;
- combination accounting (S6, AC-OOS-7);
- benchmark reporting consolidated (D-EV-6).

No decision is approved.

**Decision-ID namespaces:**
- `D-EV-1` to `D-EV-21` are empirical-validation decisions (plan §10).
- `Tracker D11`, `Tracker D12`, `Tracker DATA`, `Tracker D15`, `Tracker D16`, `Tracker SCHED` and `Tracker STRAT` are existing roadmap tracker approvals.
- `M15 D…` refers to `JOHANNA_M15_IMPLEMENTATION.md`.
- A bare `D1` beside other timeframes is a timeframe (plan §0.1).
**No empirical validation has occurred. No data has been collected, registered or replayed.**

**Rules** (as `JOHANNA_STRATEGY_RESEARCH_REGISTER.md`):
1. Nothing is marked Resolved without linked evidence.
2. A value becomes Approved only with your recorded decision.
3. Unknown values stay `PENDING_USER_DECISION` or `UNKNOWN`, never a guessed number.
4. Entries are superseded, never deleted.

**Status values:** `Open` · `Blocked` · `Ready` · `In progress` · `Evidence collected` · `Answered (inconclusive)` · `Answered` · `Superseded`.

---

## 1. Research questions

| Id | Question | Stage | Status | Blocked by |
|---|---|---|---|---|
| RQ-EV-1 | Measurable predictive value of the four-strategy system (against null benchmarks N1/N2, whose specifications are incomplete) | B, C | Blocked | G-1, G-4; D-EV-6 (NB-1 to NB-7) |
| RQ-EV-2 | Independent performance of each strategy | B | Blocked | G-1 (BR/RR/LS), G-3, G-4 |
| RQ-EV-3 | Does coordination add value over independent strategies? | C | Blocked | G-1, Stage B |
| RQ-EV-4 | Frequency of agreement, disagreement, overlap and conflict | C | Blocked | G-1 |
| RQ-EV-5 | Consistency across market regimes (T6 states at decision time) | B, C | Blocked | Stage B |
| RQ-EV-6 | Sensitivity to transaction costs (gross, scenario-net and verified-net feasibility kept separate) | D | Blocked | G-5, G-12; D-EV-7, D-EV-19, D-EV-20, Tracker D15 |
| RQ-EV-7 | Usefulness of M15 with H4 context (descriptive stratification only) | B (M15) | Blocked | G-2, G-4 (no M15/H4 data); D-EV-3 |
| RQ-EV-8 | Future ML meta-filter (veto-only) without lookahead | F | Blocked | Stage B; G-7; D-EV-12, D-EV-15 |
| RQ-EV-9 | Future news/context veto (veto-only) | G | Blocked | G-6 (no point-in-time calendar); D-EV-13 |
| RQ-EV-10 | Backtest compared with controlled demo observations | H | Blocked | G-8; D-EV-14, Tracker SCHED |

Existing related questions stay in `JOHANNA_STRATEGY_RESEARCH_REGISTER.md`:
- RQ-TC-1 to RQ-TC-7;
- RQ-BR-*, RQ-RR-*, RQ-LS-*;
- RQ-X-1 to RQ-X-3;
- RQ-G-1 to RQ-G-3.

## 2. Gaps and unknowns (from inspection, plan §1.3–§1.4)

| Id | Item | Type |
|---|---|---|
| G-1 | Replay evaluates T6 trend continuation only. No four-strategy suite, no coordinator | Gap |
| G-2 | Replay timeframes H1/H4/D1 only. No M15, no H4 context alignment | Gap |
| G-3 | Replay Phase 4 assessment built for trend continuation's structure | Gap |
| G-4 | Only EURUSDc H1 (c2) data exists. Every other combination unavailable | Gap |
| G-5 | No verified costs (bar spreads LOW grade only; production `COST_TERMS` empty) | Gap |
| G-6 | No historical point-in-time calendar or news archive | Gap |
| G-7 | No ML code or dependency | Gap |
| G-8 | No demo execution path (execution disabled); shadow covers trend continuation only | Gap |
| G-9 | No trading-session definition for breakdowns | Gap |
| G-10 | No gap-caused R1 attribution for the 5% flag | Gap |
| G-11 | No opportunity-episode grouping (repeats on consecutive candles); identity rules E-1 to E-7 unresolved (plan §4.5) | Gap |
| G-12 | Spread double-counting risk: replay fills include one constant assumed spread (per-candle `spread_points` unused), while the cost calculator prices entry and exit spread separately from those fills. No accounting specification exists (plan §5.D.5) | Gap |
| G-13 | No verified-net feasibility basis: no verified cost evidence, no approved minimum grade (plan §5.D.6) | Gap |
| G-14 | Phase 3 Day 1 full regression not green on either interpreter (one browser failure each; not re-run in isolation; cause unconfirmed; plan §1.6). AC-ENG-8 not met by the current state. Isolated re-runs are diagnostic only and cannot meet it. The failures stay in the evidence. Phase 3 Day 1 pending your review; no Phase 3 Day 2 work authorised | Status |
| U-1 | Exness M15 history depth for the cent symbols | Unknown |
| U-2 | Account type, commission and swap terms for the `c` symbols | Unknown |
| U-3 | Meaning of MT5 bar `spread_points` on this server (minimum, average or close value) | Unknown |
| U-4 | A licensed point-in-time historical calendar source | Unknown |
| U-5 | Live latency and slippage | Unknown |
| U-6 | Reviewer identity of past independent reviews | Unknown |
| N-1 | Research register parameter table stale for BR/RR/LS against `strategy_params` (reconciliation D-EV-18 is documentation-only) | Inconsistency |
| N-2 | Roadmap Phase 6 (ML) is scheduled before Phase 10 (historical baseline) | Inconsistency |
| N-3 | Standing constraint "no combination before independent evidence" against the existing coordinator: evaluation order resolves it (C after B) | Note |
| N-4 | Baseline protocol covers trend continuation on H1/H4/D1 only; its formal acceptance is pending | Inconsistency |

## 3. Research risks (plan §8)

| Id | Risk | Primary mitigation | Acceptance evidence |
|---|---|---|---|
| R-1 | Lookahead bias | Own window per decision; closed candles; prefix invariance | AC-ENG-3, AC-ML-2 |
| R-2 | Survivorship and selection bias | Instruments and segments fixed in advance; unavailable combinations reported | AC-DQ-5, AC-STR-5 |
| R-3 | Data leakage | Period planner, exploratory guard, claimed-run lock; purge and embargo | AC-ENG-5, AC-OOS-5 |
| R-4 | Overfitting | No tuning in baseline; selection on development only; versioning | AC-OOS-3 |
| R-5 | Insufficient sample size | ≥ 30 reporting rule; intervals; minimums `PENDING` | AC-STR-3 |
| R-6 | Regime dependence | Pre-registered regime and year breakdowns | AC-STR-5 |
| R-7 | Cost underestimation | Three scenarios and break-even cost; unknown never zero | AC-COST-* |
| R-8 | Spread and slippage modelling errors | LOW grading; stressed scenario; demo comparison | AC-COST-2, AC-DEMO-2 |
| R-9 | Duplicate opportunity counting | Episode view; duplicates counted once | AC-ENG-6, AC-CO-4 |
| R-10 | Strategy overlap | Exposure measure, union against system | AC-CO-5 |
| R-11 | Unrealistic execution assumptions | Next-open fills, stop first, adverse gaps | AC-ENG-2 |
| R-12 | Parameter instability | Sensitivity only as labelled walk-forward studies | AC-OOS-3 |
| R-13 | Multiple-testing bias | Comparisons counted; correction method `PENDING` | AC-STR-5 |
| R-14 | Historical-to-demo distribution shift | Matched records; frequency comparison | AC-DEMO-1 to AC-DEMO-4 |
| R-15 | Server-time and session-boundary errors | Per-export reassessment; flags retained | AC-DQ-2 |
| R-16 | ATR seed dependence (L-P2) | Pinned 661 window; converged-ATR rule | Contract v1 |
| R-17 | Cost double-counting (spread in fills and in the calculator) | Accounting specification SA-1 to SA-6; double-count guard | AC-COST-6 |
| R-18 | Mislabelled feasibility (scenario-net shown as verified) | Three separate feasibility outcomes | AC-COST-7 |
| R-19 | Benchmark construction bias (geometry or exposure differences read as predictive value) | No benchmark reported until NB-1 to NB-7 approved | AC-STR-4 |
| R-20 | Development findings tuned into the "baseline" | Option (b) sequence; any change is a new version | AC-OOS-1, AC-OOS-3 |

## 4. Dependencies (plan §9)

| Step | Depends on |
|---|---|
| S0 Plan accepted | Your review |
| S1 Data readiness | S0; D-EV-2; Tracker DATA, Tracker D11 |
| S2 Protocol fixed | S0; Tracker D12; D-EV-3, D-EV-4, D-EV-8, D-EV-10 |
| S3 Replay extension | S0; D-EV-11, D-EV-5, D-EV-17, D-EV-19; Phase 3 Day 1 reviewed by you; Phase 3 versions settled or frozen for research. Acceptance requires AC-ENG-7 (coordinator fingerprinted) and AC-ENG-8 (complete, successful full runs on Python 3.11 and 3.13; isolated re-runs do not count) |
| S4 Exploratory runs | S1 (exploratory-ready), S2, S3; registration approval (Tracker D11) |
| S5 Analysis plan frozen | S4 complete; D-EV-6, D-EV-7, D-EV-8, D-EV-9, D-EV-10, D-EV-16, D-EV-20 (D-EV-5, D-EV-17, D-EV-19 decided before S3); coordinator implementation fingerprint recorded (AC-ENG-7) |
| S6 Confirmatory out-of-sample (B, C, D, E) | S5; S1 confirmatory-ready for every combination; S3 accepted; claim approval (plan §5.E.3, step 5). Every pre-registered combination accounted for as included and evaluated, unavailable or ineligible, or interrupted or failed, with reasons and evidence (AC-OOS-7). One-time claim rules unchanged |
| S7 ML study (F) | S6; D-EV-12, D-EV-15 |
| S8 News-veto study (G) | S6; D-EV-13 |
| S9 Demo comparison (H) | S6; D-EV-14; Tracker SCHED or demo authorisation |

## 5. Pending decisions

| Id | Decision | Status |
|---|---|---|
| D-EV-1 | Accept the plan and this register | **ACCEPTED (2026-12-03), documents only** (decision log §8) |
| D-EV-2 | Data scope and exports (symbols × M15/H4, plus H1/D1) | `PENDING_USER_DECISION` |
| D-EV-3 | M15 periods; acceptance of the frozen H1/H4/D1 periods (Tracker D12) | `PENDING_USER_DECISION` |
| D-EV-4 | When the out-of-sample run is claimed. **Recommended: (b).** Exploratory research first, then design decisions resolved, analysis plan frozen and hashed, readiness confirmed, then one claim per combination covering all four strategies and the coordinator. No override; development findings are hypothesis-generating only | `PENDING_USER_DECISION` |
| D-EV-5 | Opportunity-episode identity rules E-1 to E-7 (structure reference, level edges, precision, interruption, changes, separation, cross-strategy overlap). Concept retained, rules unresolved; needed before S3 | `PENDING_USER_DECISION` |
| D-EV-6 | Null benchmark specifications NB-1 to NB-7 (reversed geometry, invalid reversals, matching, geometry for random entries, regime and exposure control, isolating predictive value, reproducibility, bootstrap block length, confidence level). N1/N2 are ideas only | `PENDING_USER_DECISION` |
| D-EV-7 | Cost scenario values (with Tracker D15, Tracker D16, RQ-G-3) | `PENDING_USER_DECISION` |
| D-EV-8 | Walk-forward windows; multiple-testing correction; minimum samples (RQ-G-1) | `PENDING_USER_DECISION` |
| D-EV-9 | Session definition | `PENDING_USER_DECISION` |
| D-EV-10 | Label horizon H (with M15 D4) | `PENDING_USER_DECISION` |
| D-EV-11 | Replay extension (ENG) implementation | `PENDING_USER_DECISION` |
| D-EV-12 | ML dependency and model family | `PENDING_USER_DECISION` (later) |
| D-EV-13 | Historical calendar source and licence | `PENDING_USER_DECISION` (later) |
| D-EV-14 | Demo observation source | `PENDING_USER_DECISION` (later) |
| D-EV-15 | Roadmap order: ML comparison after the historical baseline | `PENDING_USER_DECISION` |
| D-EV-16 | Definition of "value" thresholds, if any | `PENDING_USER_DECISION` |
| D-EV-17 | Include `strategy_coordination.py` in the implementation fingerprint and record the coordinator's hash in the experiment record. **Mandatory prerequisite for confirmatory replay** (S3 acceptance, S5, S6; AC-ENG-7). No confirmatory registration until done | `PENDING_USER_DECISION` |
| D-EV-18 | Documentation-only reconciliation of the stale BR/RR/LS parameter table (`JOHANNA_STRATEGY_RESEARCH_REGISTER.md` §1) against the existing `strategy_params` source (N-1). Must not change strategy implementation, parameter values, versions, the frozen feature contract or risk policy | `PENDING_USER_DECISION` |
| D-EV-19 | Spread and execution-cost accounting specification SA-1 to SA-6; needed before S3 | `PENDING_USER_DECISION` |
| D-EV-20 | Minimum evidence grade per cost component for verified-net feasibility (needs Tracker D15) | `PENDING_USER_DECISION` |
| D-EV-21 | Phase 3 Day 1 regression follow-up: optional diagnostic isolated re-runs, and new complete full regressions on Python 3.11 and 3.13. Isolated re-runs cannot satisfy AC-ENG-8; the original failures stay in the evidence; Phase 3 Day 1 pending your review; no Phase 3 Day 2 work authorised | `PENDING_USER_DECISION` |

Existing tracker approvals referenced: Tracker D11, Tracker D12, Tracker DATA, Tracker D15, Tracker D16, Tracker SCHED, Tracker STRAT (all PENDING in tracker v21; none decided here).

## 6. Acceptance criteria index (plan §6)

All are research-validity criteria. None is a profitability claim.

| Group | Ids | Count |
|---|---|---|
| Data quality | AC-DQ-1 to AC-DQ-7 | 7 |
| Backtest-engine correctness | AC-ENG-1 to AC-ENG-9 | 9 |
| Strategy evaluation | AC-STR-1 to AC-STR-8 | 8 |
| Coordination evaluation | AC-CO-1 to AC-CO-6 | 6 |
| Costs | AC-COST-1 to AC-COST-8 | 8 |
| Out-of-sample | AC-OOS-1 to AC-OOS-7 | 7 |
| ML experiment | AC-ML-1 to AC-ML-8 | 8 |
| News-veto experiment | AC-NV-1 to AC-NV-6 | 6 |
| Demo comparison | AC-DEMO-1 to AC-DEMO-6 | 6 |

## 7. Data readiness (plan §5.A.4)

| Combination | Readiness | Evidence |
|---|---|---|
| EURUSDc H1 | Dataset c2 `…_c2_d51acdd392a6`, `ACCEPTED_WITH_EXPLICIT_EXCLUSIONS`. Not registered, not replayed. Registry directory absent | `JohannaResearch\history\reports\EURUSDc_H1_*` |
| EURUSDc M15, H4, D1 | UNAVAILABLE (no file) | — |
| GBPUSDc (all) | UNAVAILABLE | — |
| USDJPYc (all) | UNAVAILABLE | — |

## 8. Decision log

| Date | Id | Decision | Evidence | Approved by |
|---|---|---|---|---|
| 2026-12-03 | — | Plan and register created (documentation only; nothing decided, run or collected) | This register; the plan | Pending your review |
| 2026-12-03 | Amendment 1 | Methodological amendments after your review feedback (documentation only; no decision approved) | Plan "Amendment 1" note | Pending your review |
| 2026-12-03 | Amendment 2 | Final review findings: namespaces, coordinator fingerprint prerequisite, regression gate, D-EV-18 scope, combination accounting, benchmark reporting (documentation only; no decision approved) | Plan "Amendment 2" note | Pending your review |
| 2026-12-03 | **D-EV-1** | **ACCEPTED.** The Empirical Validation Plan and this register are accepted as documents only. *D-EV-1 accepted. D-EV-2 to D-EV-21 and all Tracker approvals remain pending. No data collection, data registration, replay, backtesting, out-of-sample claim, or implementation is authorised by this acceptance.* | Plan sha256 `1cd0d72ea7c1dbb3bec7b3544dd18ec66d69a79b506725bbf2187572ccd9e2a3`, register sha256 `50516d0e4e02aa24a50dc30968d3420168ff0cd63f66f5d383e3086020b95bb7` (Amendment 2, before this status edit); evidence `johanna_empirical_validation_plan_amendment2_2026-12-03.zip` | User (consolidated work-cycle brief, 2026-12-03) |
