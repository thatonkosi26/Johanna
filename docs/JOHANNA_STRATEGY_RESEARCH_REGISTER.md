# Johanna — Strategy Research Register

**Date created:** 2026-11-19 · **Type:** living register (documentation only)
**Purpose:** the single place where unresolved strategy parameters, research questions, collected evidence, decisions and approval status are tracked.
**Definitions:** parameter ids (TC-P*, BR-P*, RR-P*, LS-P*) and reason codes are defined in `docs/JOHANNA_FOUR_STRATEGY_SPECIFICATION.md` §F/§B; acceptance criteria in `docs/JOHANNA_STRATEGY_ACCEPTANCE_CRITERIA.md`. This register does not redefine them.

## Rules

1. Nothing is marked **Resolved** without linked evidence (report, test output or dataset reference).
2. A value becomes **Approved** only with an explicit user decision recorded below (date, decision, evidence).
3. Values in code but not validated stay **Experimental**.
4. Unknown values are `NOT YET DEFINED` — never a guessed number.
5. Entries are not deleted; superseded entries are marked so, with the replacing entry.

**Status values:** `Open` · `Investigating` · `Evidence collected` · `Proposed decision` · `Approved` · `Rejected` · `Superseded`.

---

## 1. Parameter status

| Id | Parameter | Current value | Value status | Register status | Evidence | Decision / approval |
|---|---|---|---|---|---|---|
| TC-P1 | `adx_trend_min` | 25 | Experimental | Open | — | none |
| TC-P2 | `flat_slope_atr` | 0.25 ATR | Experimental | Open | — | none |
| TC-P3 | `pullback_lookback` | 5 | Experimental | Open | P6.1: TC4 failed 12/14 directional setups (`docs/P6_PRODUCTION_OPPORTUNITY_AGGREGATE_REPORT.md`) — observation, not a cause | none |
| TC-P4 | `touch_tolerance_atr` | 0.25 ATR | Experimental | Open | same as TC-P3 | none |
| TC-P5 | `clearance_atr` | 1.0 ATR | Experimental | Open | — | none |
| TC-P6 | `min_level_strength` | 2 | Experimental (shared by TC6 and Phase 4 revalidation) | Open | — | none |
| TC-P7 | `require_ema200_alignment` | true | Experimental | Open | — | none |
| TC-P8 | `swing_k` | 2 | Approved initial (Phase 2.1), not validated | Open | — | Phase 2.1 initial approval only |
| TC-P9 | `sr_tolerance_atr` | 0.25 ATR | Approved initial (Phase 2.1), not validated | Open | — | Phase 2.1 initial approval only |
| BR-P1 | Established-level strength | NOT YET DEFINED | — | Open | — | none |
| BR-P2 | Breakout confirmation | NOT YET DEFINED | — | Open | — | none |
| BR-P3 | Retest tolerance | NOT YET DEFINED | — | Open | — | none |
| BR-P4 | Retest observation window | NOT YET DEFINED | — | Open | — | none |
| BR-P5 | Acceptance measure | NOT YET DEFINED | — | Open | — | none |
| BR-P6 | Continuation confirmation | NOT YET DEFINED | — | Open | — | none |
| BR-P7 | Swing identification | reuse `swing_k = 2` (proposed) | Proposed | Open | — | none |
| BR-P8 | Target clearance | NOT YET DEFINED | — | Open | — | none |
| RR-P1 | Range identification | NOT YET DEFINED | — | Open | — | none |
| RR-P2 | Boundary strength | NOT YET DEFINED | — | Open | — | none |
| RR-P3 | Number of range reactions | NOT YET DEFINED | — | Open | — | none |
| RR-P4 | Minimum range width | NOT YET DEFINED | — | Open | — | none |
| RR-P5 | Reversal evidence | NOT YET DEFINED | — | Open | — | none |
| RR-P6 | Reversal confirmation | NOT YET DEFINED | — | Open | — | none |
| RR-P7 | Range-break invalidation | NOT YET DEFINED | — | Open | — | none |
| LS-P1 | Meaningful swing definition | NOT YET DEFINED | — | Open | — | none |
| LS-P2 | Equal highs/lows tolerance | NOT YET DEFINED | — | Open | — | none |
| LS-P3 | Sweep penetration | NOT YET DEFINED | — | Open | — | none |
| LS-P4 | Re-entry window | NOT YET DEFINED | — | Open | — | none |
| LS-P5 | Reversal confirmation | NOT YET DEFINED | — | Open | — | none |
| LS-P6 | Acceptance invalidation | NOT YET DEFINED | — | Open | — | none |

---

## 2. Research questions

### 2.1 Trend continuation

| Id | Question | Status | Evidence so far |
|---|---|---|---|
| RQ-TC-1 | What is the v2 (P6.2b.8) candidate frequency and Phase 4 pass rate per symbol/timeframe? | Open | v1 production: 2 R7 in 53 decisions, both rejected `target_structure` (P6.1); v2 not deployed |
| RQ-TC-2 | Why do TC1 and TC2 fail together so often (30/45)? Is it expected in non-trending markets or a definition issue? | Open | P6.1 observation only |
| RQ-TC-3 | Is TC4's 5-candle / 0.25 ATR pullback definition too narrow? | Open | P6.1: 12/14 directional setups failed TC4 — observation only |
| RQ-TC-4 | How often does a valid TC6 level still fail Phase 4 gross/net 1:2? | Open | P6.2b.7 synthetic: 1.0 ATR clearance gave gross 0.41 in one case — illustration, not a rate |
| RQ-TC-5 | How often does peerless T4 continuity reject windows (`gap_unknown`)? | Open | P6.1: one scheduled R1 `closed_history_gap, gap_unknown` |
| RQ-TC-6 | Is cent-symbol D1 history deep enough for 661 candles? | Open | D1: 0 production decisions (P6.1); unverified |
| RQ-TC-7 | How often is an R7 structurally infeasible for gross 1:2 because the stop reference is the last *confirmed* swing (pullback extremes confirm 2 candles later)? Would evaluating after confirmation change feasibility and outcomes? | Investigating (measurement only) | Algebra: feasible only if `D_t ≥ 2·D_s + 0.5` ATR; EURUSD H4 v2 candidate: `D_s` 1.23 ATR, estimate 0.92 (`docs/JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md` §5). Measured from now on by the non-gating `strategy_diagnostics` (TC-I1, TC-I4) — no rule change |

### 2.2 Breakout and retest

| Id | Question | Status |
|---|---|---|
| RQ-BR-1 | How should "established before the break" be measured without look-ahead? | Open |
| RQ-BR-2 | What breakout confirmation separates genuine from false breaks on these instruments? | Open |
| RQ-BR-3 | Distribution of retest depth and time-to-retest (informs BR-P3, BR-P4) | Open |
| RQ-BR-4 | Can T5 levels represent a broken level used from the other side, given no role reversal (U9)? | Open |
| RQ-BR-5 | In which regimes (`trending`, `transitional`) is the setup evaluated? | Open |
| RQ-BR-6 | How are multiple nearby levels handled at break and target selection? | Open |

### 2.3 Range reversal

| Id | Question | Status |
|---|---|---|
| RQ-RR-1 | Regime-based (`ranging`) vs boundary-based range identification — which, or both? | Open |
| RQ-RR-2 | Minimum reactions per boundary and maximum range age | Open |
| RQ-RR-3 | Minimum width relative to spread, costs and ATR for net 1:2 viability | Open (depends on approved cost evidence) |
| RQ-RR-4 | What reversal evidence is measurable from closed candles only? | Open |
| RQ-RR-5 | How quickly must a range break invalidate open evaluations? | Open |
| RQ-RR-6 | Behaviour near the ADX 20 regime boundary | Open |

### 2.4 Liquidity sweep and reversal

| Id | Question | Status |
|---|---|---|
| RQ-LS-1 | Which swing extremes are "meaningful" (prominence, age, timeframe)? | Open |
| RQ-LS-2 | Are T5 clusters an adequate proxy for equal highs/lows? | Open |
| RQ-LS-3 | Exclusivity rule between a sweep and a breakout for the same event | Open |
| RQ-LS-4 | Regime dependence of sweep outcomes | Open |
| RQ-LS-5 | Penetration and re-entry-window distributions | Open |
| RQ-LS-6 | Should the stop reference be the sweep extreme, and does that need any Phase 4 methodology change? (Any change requires explicit approval) | Open |

### 2.5 Cross-strategy and evaluation

| Id | Question | Status |
|---|---|---|
| RQ-X-1 | How are same-direction candidates from several strategies sized/limited (correlated exposure)? | Open |
| RQ-X-2 | Should an opposing qualified candidate block approval of another? | Open (interim: surface both, approve neither automatically) |
| RQ-X-3 | Duplicate key definition across strategies | Open (proposed key in spec §E) |
| RQ-G-1 | Minimum historical sample size per strategy/symbol/timeframe | Open |
| RQ-G-2 | Minimum forward-shadow period and sample | Open |
| RQ-G-3 | Cost scenarios to use until production cost evidence is approved | Open |

---

## 3. Decision log

| Date | Id | Decision | Evidence | Approved by |
|---|---|---|---|---|
| 2026-11-19 | Spec | Four-strategy specification, acceptance criteria and this register created (documentation only; no parameter decided) | — | Pending user review |
| 2026-11-20 | TC-I1 etc. | Non-gating trend-continuation diagnostics implemented in source (evidence only; no threshold, check or rule changed; no parameter decided). Strategies 2–4 executable implementation recorded as BLOCKED pending parameter approval (spec §J) | `docs/JOHANNA_TREND_CONTINUATION_IMPROVEMENT_REGISTER.md`; `tests/test_strategy_diagnostics.py` | Engineering work under the user's 2026-11-20 workday authorisation; parameters still pending user decision |

## 4. Standing constraints (not open questions)

- No non-structural target methods; every target passes the shared structural-target contract.
- Phase 4 policy unchanged: 0.5 % per trade, 2 % daily on min(balance, equity), net 1:2, fresh equity, verified costs, manual execution.
- Unknown costs are never zero.
- No strategy combination, ranking, voting or ML before each strategy has independent evidence.
