# Johanna — D6 Strategy-Parameter Research Plan (TC2 context; BR1, RR3, LS1)

**Prepared:** 2026-12-08 · **Extended:** 2026-12-09 (§2.5 TC2, §7–§9) · **Type:** research preparation, documentation only.
**Authority:** D6 as approved on 2026-12-08: inventory and rationale, evidence gaps, methodology and evaluation plan only. The parameters stay provisional, there is no out-of-sample tuning, and nothing changes silently.
**Not authorised by this document:**
- any parameter change;
- data collection or export;
- experiment registration;
- replay;
- an out-of-sample claim;
- promotion of any value to "validated".

The values in `src/johanna/analysis/strategy_params.py` are unchanged. Parameter set `strategies-provisional-2026-11-21`, status `PROVISIONAL_UNVALIDATED`.

## 1. Current state (verified 2026-12-08)

| Fact | Evidence |
|---|---|
| Every BR/RR/LS value is provisional and was chosen without data | Module docstring and `PARAMETER_STATUS = "PROVISIONAL_UNVALIDATED"` |
| Every strategy result carries the parameter set and status | `StrategyParameters.describe()` and the strategy outputs; a provisional result cannot pass as validated |
| Consistency constraints are enforced at construction | `__post_init__`: positive integers, finite non-negative numbers, `ls_min < ls_max`, `br_retest_window ≤ br_break_lookback`, `ls_reclaim_window ≤ ls_sweep_lookback`, strengths ≥ shared minimum |
| The parameter module is inside the replay implementation fingerprint | `replay_registry.IMPLEMENTATION_SOURCES` contains `analysis/*.py`, so any value change alters the experiment identity |
| No empirical result exists for BR1, RR3 or LS1 on any instrument or timeframe | Empirical validation register: D-EV-2 to D-EV-21 pending, no replay run |

## 2. Inventory and rationale

The rationale is quoted in short form from `PARAMETER_REGISTER`. "Sensitivity class" is a **prior judgement** about how strongly the value is likely to affect qualification counts. It is not a measurement.

### 2.1 Breakout and retest (BR1)

| Id | Field (value) | Rationale (register) | Alternatives recorded | Sensitivity class |
|---|---|---|---|---|
| BR-P1 | `br_min_level_strength` (2) | ≥ 2 confirmed pivots, as TC6 and the shared level contract | 3 pivots; recency-weighted | High: changes the set of levels |
| BR-P2 | `br_break_close_atr` (0.25) | Close ≥ 0.25 ATR beyond the edge, the T5 clustering tolerance | 0.5 ATR; two closes | High |
| — | `br_break_lookback` (20) | Candles searched for the break | — (no register row) | Medium |
| BR-P3 | `br_retest_tolerance_atr` (0.25) | Retest within 0.25 ATR of the broken edge | 0.5 ATR; raw interval | High |
| BR-P4 | `br_retest_window` (10) | Older breaks are stale | 5 or 20 | Medium |
| BR-P5 | `br_hold_tolerance_atr` (0.25) | No close back inside by more than 0.25 ATR | Raw level; time-above | Medium (shared boundary with LS, RQ-LS-3) |
| BR-P6 | `br_confirmation_window` (3) | Confirmation at most 3 candles old | Last candle; two closes | Medium |
| BR-P7 | T5 `swing_k = 2` | Existing pivots reused | none | Out of scope (shared with T5/TC) |
| BR-P8 | `br_clearance_atr` (1.0) | Opposing level ≥ 1.0 ATR, as TC6; Phase 4 1:2 is final | 0.5 ATR; none | Medium (Phase 4 also filters) |

**Gap:** `br_break_lookback` has no register row of its own. Section 5 asks for one to be added; adding it would be a documentation change only.

### 2.2 Range reversal (RR3)

| Id | Field (value) | Rationale (register) | Alternatives recorded | Sensitivity class |
|---|---|---|---|---|
| RR-P1 | regime + boundaries | "Ranging" regime plus a qualifying support and resistance | Boundaries only; containment ratio | High: definitional |
| RR-P2/P3 | `rr_boundary_strength` (2) | Each boundary ≥ 2 pivots; reactions = pivot count | 3 pivots; non-pivot touches | High |
| RR-P4 | `rr_min_width_atr` (3.0) | Room for a 2:1 ratio after the 0.25 ATR buffer | 2.0 or 4.0; cost-scaled | High: interacts with costs (D15) |
| RR-P5 | `rr_touch_tolerance_atr` (0.25) | Reaction within 0.25 ATR, closing back inside | Wick/body; multi-candle | Medium |
| RR-P6 | confirmation rule | Close beyond the reaction candle's opposite extreme | Within 3 candles; momentum | Medium |
| RR-P7 | `rr_break_lookback` (10) / `rr_break_close_atr` (0.25) | A close ≥ 0.25 ATR beyond within 10 candles breaks the range | Raw edge; 20 candles | Medium |

### 2.3 Liquidity sweep and reversal (LS1)

| Id | Field (value) | Rationale (register) | Alternatives recorded | Sensitivity class |
|---|---|---|---|---|
| LS-P1 | `ls_reference_strength` (2) | Equal extremes as T5 clusters ≥ 2, or the last swing | Prominence; ≥ 3 | High |
| LS-P2 | T5 `sr_tolerance_atr` (0.25) | Existing clustering tolerance | 0.1 ATR; points | Out of scope (shared with T5) |
| LS-P3 | `ls_min/max_penetration_atr` (0.1 / 1.5) | Less is noise, more is a breakdown | 0.05–1.0; no maximum | High |
| LS-P4 | `ls_reclaim_window` (2) | Close back inside on the sweep candle or within 2 | Same candle; 3 | High (shared classifier, RQ-LS-3) |
| — | `ls_sweep_lookback` (5) | Sweep candle at most 5 before the last | — (no register row) | Medium |
| LS-P5 | confirmation rule | Close beyond the sweep candle's opposite extreme | Reclaim alone; two closes | Medium |
| LS-P6 | `ls_acceptance_closes` (2) | Two closes beyond = accepted (breakout domain) | 1 or 3; distance | High (BR/LS boundary) |
| — | `ls_clearance_atr` (1.0) | As BR-P8 | — | Medium |
| RQ-LS-6 | structure reference | Sweep extreme; Phase 4 stop method unchanged | Swept level; last swing | High: affects the stop |
| RQ-LS-3 | shared breach classifier | One classifier; an event never qualifies for both | Priority (rejected) | High: correctness, not tuning |

**Gaps:** `ls_sweep_lookback` and `ls_clearance_atr` have no register rows of their own.

### 2.4 Shared and coordination rules

| Id | Rule | Status |
|---|---|---|
| `min_level_strength` (2) | Shared floor (as TC-P6) | Not a D6 tuning target: changing it affects TC2 as well |
| RQ-X-2 | Opposing candidates are both surfaced, none preferred | Interim rule; a preference needs evidence |
| RQ-X-3 | Duplicate key: symbol, timeframe, direction, candle and level edges | Relates to D-EV-5 E-2/E-7 (episode identity) |

### 2.5 Trend continuation (TC2), applicable context only

TC2's parameters are in `analysis/features.py` (`DecisionParameters`) and the research register (TC-P1…TC-P9). They are **not** D6 tuning targets.
- TC-P8 (`swing_k`) and TC-P9 (`sr_tolerance_atr`) are "approved initial (Phase 2.1), not validated".
- The rest are experimental.

They matter to D6 in three ways:

| Interaction | Why it matters for BR1/RR3/LS1 |
|---|---|
| TC-P6 `min_level_strength` (2) is the shared floor | Raising it changes BR-P1, RR-P2 and LS-P1 eligibility and TC6 at once. It must be varied, if ever, as a cross-strategy experiment |
| TC-P8/TC-P9 define T5 pivots and level clusters | BR-P7 and LS-P2 reuse them unchanged. Varying them changes the level universe for every strategy and invalidates per-strategy comparisons |
| The coordinator (RQ-X-2/X-3) compares TC2 with BR1/RR3/LS1 | Qualification-rate changes in one strategy change coordination outcomes (CONFLICT_NO_PREFERENCE, duplicates) for the others. Sensitivity runs must report coordinator outcomes alongside per-strategy rates |

TC2 is evaluated in the same runs as a **reference arm** with frozen parameters, so cross-strategy overlap is measured against an unchanged baseline. No TC parameter is varied under D6.

## 3. Evidence gaps

| # | Gap | Why it blocks evaluation | Depends on |
|---|---|---|---|
| G1 | No continuous history exists for M15, the only decision-eligible timeframe. H1 exists for EURUSDc only | Without data no rate or sensitivity can be measured | D-EV-2, Tracker DATA (exports need separate approval) |
| G2 | No accepted periods for M15. The H1/H4/D1 periods are frozen in code but not formally accepted | Tuning without a pre-registered split leaks out-of-sample information | D-EV-3, Tracker D12 |
| G3 | No episode identity | Qualification counts double-count repeated candles; signal-view metrics are undefined | D-EV-5 |
| G4 | The replay engine runs TC only | BR1, RR3 and LS1 cannot be replayed | D-EV-11 |
| G5 | The coordinator is not in the implementation fingerprint (§4 of the M15 offline design) | Confirmatory results would not pin coordinator behaviour | D-EV-17 |
| G6 | No spread/cost accounting specification; production cost terms are empty (D15) | Net feasibility, and therefore RR-P4's cost scaling, cannot be judged | D-EV-19, D15 |
| G7 | Three fields have no register rows (`br_break_lookback`, `ls_sweep_lookback`, `ls_clearance_atr`) | Their rationale is not traceable | Documentation change only (proposed, not made) |
| G8 | No minimum-sample rule for a sensitivity conclusion | Small counts invite over-reading | This plan, §4.4 (proposed) |

## 4. Methodology (proposed for decision)

### 4.1 Principles

1. **Development data only.** Parameter work uses the development period. The out-of-sample period is never read for parameter choice. Each combination gets one out-of-sample run, as the replay registry already enforces with a one-time claim.
2. **Pre-registration before looking.** The candidate grid, the metrics, the decision rule and the minimum counts are fixed and fingerprinted before any development run.
3. **Correctness before calibration.** Acceptance criteria C-1 to C-19 (`JOHANNA_STRATEGY_ACCEPTANCE_CRITERIA.md`) are already a precondition. Parameter work never relaxes a correctness check.
4. **Robustness, not optimisation.** The question is "is the provisional value inside a stable region?", not "which value maximises a metric?". Only a value that is clearly unstable or degenerate is a candidate for change, for example when it yields no qualifications, or qualifications in every window.
5. **No silent change.** A change needs a new `PARAMETER_SET` id, a register row with the evidence reference, an updated register status, a new implementation fingerprint and your explicit approval.

### 4.2 Measures (development period, per strategy × instrument × timeframe)

| Measure | Definition | Purpose |
|---|---|---|
| Qualification rate | Qualified evaluations ÷ evaluable evaluations | Detect degenerate values |
| Episode rate | Episodes per 1,000 closed candles (after D-EV-5) | Count independent opportunities |
| Rejection-reason mix | Share of each reason code among rejections | Show which parameter binds |
| Phase 4 construction pass rate | Share of qualified candidates passing gross construction and gross ≥ 1:2 | Interaction with BR-P8/RR-P4 |
| Cross-strategy overlap | Share of BR/LS events on the same level and candle (RQ-LS-3 must give 0 dual qualifications) | Correctness of the shared classifier |
| Outcome measures (only after D-EV-19) | Stop/target outcome and duration distributions, with costs per the accounting specification | Reported, never used for one-at-a-time optimisation |

### 4.3 Sensitivity design

- **One-factor-at-a-time** around the provisional value, using the alternatives already in the register, e.g. BR-P2 ∈ {0.25, 0.5}; BR-P4 ∈ {5, 10, 20}; RR-P4 ∈ {2.0, 3.0, 4.0}; LS-P3 maximum ∈ {1.0, 1.5, none}; LS-P4 ∈ {0, 2, 3}; LS-P6 ∈ {1, 2, 3}.
- **Paired interactions only where the register names a shared boundary:**
  - BR-P5 × LS-P4 × LS-P6, the breach classifier;
  - RR-P4 × BR-P8, with the Phase 4 1:2 rule.
- A grid point that violates `__post_init__` constraints is invalid and recorded as such, never coerced.
- Every grid point is a separate registered development experiment. The grid size counts towards the multiple-comparison note in the report.

### 4.4 Decision rule (proposed)

- **Keep the provisional value** when the qualification and construction rates at the neighbouring grid points stay within a pre-registered band of the provisional value's rates. The band is to be decided with the plan, for example a ratio between 0.5 and 2.0.
- **Flag for review** when a neighbour changes a rate by more than the band, or the provisional value is degenerate.
- **No conclusion** when a cell has fewer than a pre-registered minimum of episodes (proposed: 30). The cell is reported as "insufficient observations".
- A flag is evidence for your decision. It is never an automatic change.

### 4.5 Sample sufficiency and statistical evaluation (proposed)

| Quantity | Unit of analysis | Minimum for a conclusion | Reporting |
|---|---|---|---|
| Qualification rate | Evaluable closed candles per cell (strategy × instrument × timeframe × grid point) | ≥ 2,000 evaluable candles **and** ≥ 30 episodes | Rate with a Wilson 95 % interval |
| Rate ratio, neighbour vs provisional | Episodes | Both arms ≥ 30 episodes | Ratio with a 95 % interval (log-scale normal approximation); the band test in §4.4 uses the interval, not the point |
| Rejection-reason mix | Rejections | ≥ 100 rejections | Shares; no test, descriptive only |
| Outcome measures (after D-EV-19) | Simulated positions (one stream per strategy) | ≥ 30 closed positions; censored positions counted separately | Medians and quantiles with bootstrap intervals (block bootstrap by calendar week, to respect serial dependence) |

**Rules:**
- **Episodes, not candles,** are the independent unit for rates that feed decisions. Consecutive qualified candles are one episode once D-EV-5 is decided.
- **Multiplicity:** with *k* grid points per parameter, a flag needs the interval to clear the band at the Bonferroni-adjusted level (95 % → 1 − 0.05/k). The report states *k* and the total number of comparisons.
- **No pooling across instruments or timeframes** for a decision unless a pre-registered homogeneity check passes: interval overlap across cells. Pooled figures may be shown, labelled descriptive.
- A cell below the minimum is reported as **insufficient observations**, with its counts. It never contributes to a flag.

### 4.6 Development, validation and out-of-sample separation (proposed)

| Segment | Use | Access rule |
|---|---|---|
| **Development** | Grid runs, sensitivity, flags (E4) | Repeated access allowed; every run registered |
| **Validation** (inner hold-out: the final 25 % of the development period by calendar time) | Confirms that a flagged region is not an artefact of one sub-period; checks a proposed changed value **once** | Accessed only after the development decision for that parameter is frozen; one look per proposed parameter set |
| **Out-of-sample** (the frozen period; H1/H4/D1 from 2023-09-01, M15 per D-EV-3) | The single confirmatory run of the final frozen set (E7) | One claimed run per combination (registry one-time claim). Never used for parameter choice |

- A warm-up gap equal to the longest lookback separates segments, so no indicator state crosses a boundary.
- Episodes never span a boundary (D-EV-5 E-6).
- Segment boundaries are part of the pre-registration fingerprint (E1).

## 5. Evaluation plan and sequencing

| Step | Content | Gate |
|---|---|---|
| E0 | Add register rows for the three unregistered fields (G7). Documentation only; no value change | Your approval of this document |
| E1 | Freeze this plan (grid, measures, bands, minimum counts) as a fingerprinted pre-registration | Your approval; D-EV-3 periods accepted |
| E2 | Data readiness for the chosen combinations | D-EV-2, Tracker DATA (exports separately approved) |
| E3 | Episode identity and replay extension for BR1/RR3/LS1 | D-EV-5, D-EV-11, D-EV-17 |
| E4 | Development-period sensitivity runs, one registered experiment per grid point | Tracker D11 stage approvals |
| E5 | Report: per-cell tables, flags, insufficient cells and a multiple-comparison note | — |
| E6 | Your decision per flagged parameter: keep, or change with a new parameter set | Explicit approval |
| E7 | One out-of-sample run per combination with the frozen set | Separate approval; one-time claim |

No step is started by this document.

## 7. Overfitting risks and controls

| Risk | Mechanism | Control |
|---|---|---|
| Selection on noise | Many grid points; the best-looking one is chosen | Robustness rule, not optimisation (§4.1-4); multiplicity adjustment (§4.5); keep the provisional value unless it is clearly unstable or degenerate |
| Garden of forking paths | Metrics, bands or cells chosen after looking | Pre-registration fingerprint (E1) before any development run |
| Leakage into out-of-sample | Re-using the out-of-sample period after a disappointing result | One-time claim enforced by the registry; out-of-sample never read before E7 |
| Validation re-use | Several proposed sets checked on the same hold-out | One look per proposed set; every look recorded |
| Interaction blindness | One-factor changes look safe alone but interact | Paired runs for the named shared boundaries (§4.3); breach-classifier invariant (zero dual qualifications) checked in every run |
| Cost blindness | Qualification looks good, but net outcomes are negative | Outcome measures only after D-EV-19; RR-P4 decisions deferred until costs are evidenced (D15) |

## 8. Regime dependence

Strategy definitions are regime-conditional: RR3 requires the "ranging" regime, and TC2 trending structure. Qualification rates therefore move with market regime, not only with parameters.
- **Stratify** every rate by the existing regime label (trending / ranging / transitional) and by calendar year. Report the strata next to the pooled figure.
- **Stability criterion:** a parameter region is "stable" only if the band test (§4.4) holds in every stratum with sufficient observations. A region that holds only in one regime is flagged "regime-dependent", not "stable".
- **No regime-specific parameter sets** are proposed. They would multiply the parameter count and the overfitting risk, and would need a separate decision.
- **Structural breaks** (for example a changed broker spread regime or session hours) are recorded as limitations when visible in the data-quality reports, and are never silently filtered.

## 9. Evidence requirements per parameter decision

A future change request for any parameter must include:
1. the pre-registration fingerprint and the registered experiment ids;
2. per-cell tables with counts, intervals and insufficient cells;
3. regime and calendar strata;
4. the multiplicity statement;
5. the validation look result;
6. coordinator outcome changes;
7. the proposed new `PARAMETER_SET` id and register rows.

Without all seven, no change is proposed.

## 6. What this plan will not do

- Tune on, inspect, or report out-of-sample data before E7.
- Change any value, the parameter-set id or the status without E6 approval.
- Present a sensitivity result as profitability evidence or as validation.
- Use H1/H4/D1 results as a substitute for M15.
- Introduce maximum holding periods or time exits (not part of D6).
