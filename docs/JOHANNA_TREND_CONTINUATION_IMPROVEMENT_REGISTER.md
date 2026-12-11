# Johanna — Trend Continuation Improvement Register

**Created:** 2026-11-20 · **Type:** living register (documentation only)
**Analysis and evidence:** `docs/JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md` (section numbers below refer to it). Strategy-wide parameters and questions remain in `docs/JOHANNA_STRATEGY_RESEARCH_REGISTER.md`.

## Rules

1. **Baseline:** the TC1–TC6 implementation (decision version 2, P6.2b.8 contract, `DecisionParameters` defaults) is the baseline for every comparison.
2. **One change per experiment.** Every entry is tested alone against the baseline.
3. **Phase 4 is final authority.** No entry may weaken the 1:2 gross or net requirement, the structural stop rules or the target contract. Any Phase 4 change needs explicit approval and outcome evidence.
4. **Status values:** `Proposed` → `Approved for research` → `Under test` → `Evidence collected` → `Accepted` / `Rejected`. **All entries are currently `Proposed` only.**
5. **No implementation without a recorded user decision** (date, decision, evidence) in the decision log below.

## Register

| ID | Improvement | Current limitation | Evidence | Expected benefit | Potential downside | Testing method / validation criterion | Priority | Status |
|---|---|---|---|---|---|---|---|---|
| **TC-I1** | Record a structural-feasibility diagnostic in T6 evidence: `D_s` (distance from the close to the last confirmed swing), `D_t` (to the TC6 near edge) and the implied gross R:R. **Not a gate** | Feasibility is invisible until Phase 4. TC6 clearance ≥ 1 ATR does not imply 1:2: feasible only if `D_t ≥ 2·D_s + 0.5` | **[V]** algebra (§5.1); EURUSD H4 0.92; P6.2b.7 synthetic 0.41 | Shows how many R7s are structurally infeasible, and why | None to qualification. Gating use would need a separate decision (P6.2b.8 excluded a T6 R:R filter) | Unit tests that the diagnostic matches Phase 4's gross R:R on fixtures (same close-based reference). **Criterion:** diagnostic and Phase 4 gross R:R agree within spread effects on 100% of fixture cases | **High** | Proposed |
| **TC-I2** | Baseline offline replay of the unchanged T1–T6 + Phase 4 pipeline over all 9 symbol/timeframe combinations | The funnel rests on 53 v1 records over about 2 days, mostly EURUSD/USDJPY H1; D1 was never evaluated | P6.1 limitations (§1, §4) | A representative R1–R7 and per-check distribution, plus the feasibility rate | Needs data-access approval (archive under `data/`); runtime | Prefix-invariance (no look-ahead) verified. **Criterion:** frequencies reported per combination, with sample sizes and confidence intervals | **High** | Proposed (needs data-access approval) |
| **TC-I3** | Persist the missing evidence: TC6 evidence ID, T4 reason codes, failed-check details | v1 funnel causes partly unrecoverable: 5 R1 causes unknown, TC6 case unknown | P6.1 §5, §11 | Future funnels become diagnosable | Journal schema/evidence change (versioned) | Journal tests. **Criterion:** every R1 and TC6 outcome is attributable to one code | **High** | Proposed |
| **TC-I4** | Research the stop-reference timing mismatch: the last *confirmed* swing against the pullback extreme (confirmed 2 candles later); effect of waiting for pullback-pivot confirmation | R7 can fire on the touch candle, so Phase 4's stop uses an older, farther swing | **[V]** swing confirmation and Phase 4 stop rule; EURUSD H4: `D_s` 1.23 ATR vs pullback high about 0.03 ATR | Possibly many more feasible candidates, with structurally meaningful stops | Nearer stops are hit more often; waiting gives a worse entry or missed moves. **A Phase 4 stop change is out of scope without explicit approval** | Outcome-labelled replay (§7). **Criterion:** net expectancy and drawdown versus baseline out of sample, cost-inclusive, n ≥ the agreed minimum (RQ-G-1) | **High** (research only) | Proposed |
| **TC-I5** | Pullback definition: a one-sided band (touch or penetration up to X ATR, V1 kept), plus depth, duration and counter-momentum | The absolute ±0.25 ATR band rejects deeper pullbacks and accepts drifts; it is the main setup filter (12/14 failures) | **[V]** rule; **[H-obs]** P6.1 | Better-defined pullbacks; nearer pullback structure | More noise if loosened; extra parameters | Single-variant replay. **Criterion:** better out-of-sample net R per candidate without lower feasibility; frequency change reported | Medium | Proposed |
| **TC-I6** | Level construction: breach invalidation and role reversal first; recency/age second | No age limit; broken levels kept on their pivot side; no role reversal, so TC6 may miss nearer obstacles or pick stale targets | **[V]** T5 clustering | More realistic targets and obstacles | Complexity; fewer or different targets. The contract itself is not changed | Replay comparing target-hit rates and feasibility. **Criterion:** target-hit rate and net R not worse out of sample | Medium | Proposed |
| **TC-I7** | Entry confirmation alternatives to TC5: close beyond the prior candle's extreme, short swing break, body/ATR, momentum | TC5 is only "close beyond EMA20"; interacts with TC-I4 | **[V]** rule | Better entries; nearer stops | Later entries, less remaining reward. **Must be tested separately from TC-I4** | Single-variant replay. **Criterion:** out-of-sample net expectancy versus baseline | Medium | Proposed |
| **TC-I8** | TC1/TC2 strictness: slope redundancy (TC2's slope vote implies TC1's slope); four-of-four votes | TC1 and TC2 fail together in 30/45; R4 10/53 | **[V]** rule; **[H-obs]** P6.1 | Clarity; possibly more valid directional setups | Loosening risks more false trends | Variant: report which vote blocks most often first (diagnostic), then a single-variant test. **Criterion:** no loss of out-of-sample net R | Medium-low | Proposed |
| **TC-I9** | Volatility, cost and remaining-move diagnostics: spread/ATR, cost/ATR, `D_t` in pips, ATR expansion/contraction | Low volatility is ignored; net R:R depends on costs in price, not in ATR | **[Hyp]**; production costs unverified | Anticipates net-R:R failures | Depends on cost evidence that doesn't exist yet | Cost-sensitivity replay by volatility regime. **Criterion:** documented net feasibility by regime | Medium-low (after cost evidence) | Proposed |
| **TC-I10** | Trend-maturity signals: ADX slope, RSI regime, displacement from EMA50, slope deceleration | ADX > 40 is only a caution; maturity otherwise ignored | **[H-obs]** 1 extended candidate, no outcome | May separate continuation from exhaustion | Overfitting; fewer candidates. **High ADX is not evidence of a bad trade** | Outcome-labelled replay by ADX band. **Criterion:** a significant out-of-sample difference before any rule | Low | Proposed |
| **TC-I11** | Higher-timeframe confirmation (H1+H4, H4+D1) | Single timeframe only | None | Fewer counter-trend signals | Fewer candidates; D1 needs about 2.6 years of history (cent-symbol depth unverified; D1 never evaluated) | Experimental variant after TC-I2. **Criterion:** out-of-sample gain exceeding the frequency loss | Low | Proposed |
| **TC-I12** | Multi-factor level scoring (touches, age, recency, zone width) | Strength = pivot count | **[V]** | Possibly better targets | High overfitting risk | Only after TC-I6. **Criterion:** out-of-sample improvement over TC-I6 | Low | Proposed |
| **TC-I13** | Stacking several new filters at once | — | — | — | Overfitting; candidate starvation | **Not recommended.** Any combination only after each component passes alone | Low (do not pursue) | Proposed (not recommended) |

## Implementation state (2026-11-20)

Measurement-only parts were implemented in `src/johanna/strategy_diagnostics.py` (attached to the analysis envelope as `strategy_diagnostics`, next to the unchanged T6 result; tests `tests/test_strategy_diagnostics.py`). **None of them changes a check, rule, candidate, Phase 4 or any risk limit; none is stored in the journal; no threshold was introduced.** Gating or rule changes remain `Proposed`.

| ID | What was implemented (evidence only) | Changes decisions / Phase 4 / risk? | Not measurable from T6 evidence (reported unavailable) | State |
|---|---|---|---|---|
| TC-I1 | `structural_feasibility`: swing reference (`L_last`/`H_last`), distance with the Phase 4 `stop_buffer_atr`, TC6 near edge, level distance, estimated gross ratio, level distance needed for the policy minimum | No / No / No | executable prices, spread, costs, tick rounding (stated in `excludes`) | Implemented (measurement); validation per the deployment report |
| TC-I4 | `confirmation.swing_reference_in_pullback_window`, `swing_reference_age_hours` | No / No / No | — | Implemented (measurement); the stop-reference *rule* question stays Proposed |
| TC-I5 | `pullback_quality`: signed depth beyond EMA20 per candle, band membership, touch age, closes against EMA20 | No / No / No | — | Implemented (measurement); rule variants Proposed |
| TC-I6 | `level_context`: strength, zone width, confirmation age, opposite-type levels between price and the level | No / No / No | breach history | Implemented (measurement); level-construction changes Proposed |
| TC-I7 | `confirmation`: close beyond the previous candle's extreme, close − EMA20 | No / No / No | candle body (no open in evidence) | Implemented (measurement) |
| TC-I8 | `tc1_tc2_overlap`: shared slope measurement, vote breakdown | No / No / No | — | Implemented (measurement) |
| TC-I9 | `volatility`: regime, percentile, ATR ratio over the window | No / No / No | spread/ATR (no quote in evidence) | Implemented (measurement) |
| TC-I10 | `trend_maturity`: ADX, margins to the existing thresholds, RSI, displacement from EMA50, slope | No / No / No | ADX change (no ADX history in evidence) | Implemented (measurement) |
| TC-I11 | `higher_timeframe`: reported unavailable | No | a second-timeframe evaluation would need extra MT5 reads — not done | Not implemented (by design) |
| TC-I2 | — | — | — | **BLOCKED**: needs approval to read the bar archive under `data/` and a backtest/replay phase |
| TC-I3 | — | — | — | **BLOCKED**: changes journaled evidence (production journal content); needs an explicit decision |
| TC-I12, TC-I13 | — | — | — | Not started (low priority / not recommended) |

## Prerequisites and ordering

```
TC-I3 (evidence) ─┐
TC-I1 (diagnostic)┼─► TC-I2 (baseline replay) ─► outcome labelling (separate approval)
                  │                                 │
                  └─────────────────────────────────┴─► TC-I4, TC-I5, TC-I7, TC-I6, TC-I8 (one at a time)
TC-I9 needs verified cost evidence · TC-I10/11/12 only after the above
```

## Open evidence gaps

1. Decision-v2 funnel across all 9 combinations.
2. Feasibility (`D_s`, `D_t`) for real candidates.
3. Any trade outcomes.
4. Verified costs.
5. T4 and TC6 codes in the journal.
6. Cent-symbol D1 history depth.

## Decision log

| Date | ID | Decision | Evidence | Approved by |
|---|---|---|---|---|
| 2026-11-20 | Register | Created. All entries proposed only; nothing implemented | `docs/JOHANNA_TREND_CONTINUATION_DIAGNOSTIC.md` | Pending user review |
| 2026-11-20 | TC-I1, I4–I10 (measurement parts) | Implemented as non-gating diagnostics under the workday authorisation; no gating, threshold or rule change | `tests/test_strategy_diagnostics.py` | Engineering authorisation; any gating use needs a user decision |
