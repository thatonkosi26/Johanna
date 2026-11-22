# Johanna — Trend Continuation Diagnostic (Phase 1: research and recommendations)

**Date:** 2026-11-20 · **Type:** read-only research. Nothing was implemented, no thresholds changed, no backtest run.
**Companion:** `docs/JOHANNA_TREND_CONTINUATION_IMPROVEMENT_REGISTER.md` (the maintained list of proposals).

**Evidence labels used throughout:**

| Label | Meaning |
|---|---|
| **[V]** | Verified from source code or an exact calculation |
| **[H-obs]** | Historical observation from existing reports |
| **[Hyp]** | Hypothesis |
| **[Rec]** | Recommendation (proposed only) |

---

## 0. Verdict

**The strategy is internally coherent and safe, but it is not aligned with Phase 4's feasibility.** The evidence is too thin to judge thresholds or profitability.

- **[V] Mechanical mismatch:** TC1–TC6 can qualify setups that Phase 4 can almost never construct at 1:2.
  - TC6 accepts a target 1.0 ATR away.
  - Phase 4's stop sits beyond the last **confirmed** swing, which can be far from the pullback that triggered the setup.
  - With a 1.0 ATR target, 1:2 is reachable only if that swing lies within 0.25 ATR of the close (§5).
- **[H-obs] Production record:** 3 trade candidates in total, and none has become a constructed trade.
  - 2 under decision version 1: both rejected by Phase 4 for a missing structural target, which P6.2b.8 has since fixed.
  - 1 under version 2: never assessed, with an indicative gross R:R of 0.92.
- **[V] Profitability cannot be assessed:** there are no completed trades, simulated or real, in any accessible evidence.

## 1. Evidence base and limits

| Source | What it gives | Population |
|---|---|---|
| Source code: `src/johanna/analysis/*`, `risk_engine.py`, `decision_journal.py` | Exact rules and thresholds [V] | — |
| `docs/P6_PRODUCTION_OPPORTUNITY_AGGREGATE_REPORT.md` (P6.1) | Production funnel [H-obs] | Decision **v1**; 53 decision records = 41 distinct candles; about 2 days (17–19 Nov); mostly EURUSD/USDJPY H1; D1 never; GBPUSD twice; 86.8% request-time |
| `docs/P6_OPPORTUNITY_DETECTION_INVESTIGATION.md` | Pipeline, coverage and constraints [V/H-obs] | — |
| `docs/P627_OFFLINE_CANDIDATE_RISK_CONSISTENCY_REPORT.md` | Synthetic TC6-to-Phase 4 matrix [V, synthetic] | Synthetic fixtures only |
| `docs/EURUSD_H4_PHASE4_ASSESSMENT_REVIEW.md` | One decision-v2 candidate, with full evidence [H-obs] | 1 candidate (EURUSD H4, 2026-11-20) |

**Not used (would need explicit approval):**
- the Parquet bar archive under `data/`;
- any further journal reads;
- a historical replay.

**Not available:** any recorded trade outcome. Sample sizes are tiny. **No statistical conclusion about thresholds is possible.**

## 2. Current strategy specification (baseline, exactly as implemented) [V]

### 2.1 Scope

- **Instruments:** EURUSD, GBPUSD and USDJPY, mapped to the broker's EURUSDc, GBPUSDc and USDJPYc.
- **Timeframes:** H1, H4 and D1 (`analysis.engine.SUPPORTED_TIMEFRAMES`).
- **Window:** 661 closed candles (`features.required_candles`), set by EMA200 convergence at 1% seed weight. That is about 27.5 trading days on H1, 110 days on H4, and about 2.6 years on D1.
- **When it runs:** at request time, only for the dashboard's selected pair and timeframe. Scheduled evaluation runs only when the shadow scheduler is on, and it is currently off.

### 2.2 Indicators (T5) and features (T6)

| Item | Definition |
|---|---|
| EMA 20/50/200 | SMA-seeded EMA, alpha = 2/(p+1) |
| RSI14 / ATR14 / ADX14 (+DI/−DI) | Wilder smoothing (alpha = 1/14) |
| Convergence | A value is usable only when the seed weight is below 1% |
| `slope50` | (EMA50[n−1] − EMA50[n−1−5]) / ATR14 (5-candle lag, in ATR units) |
| Swings | `swing_k` = 2: a pivot needs 2 candles on each side and is **confirmed only 2 candles later**. Pending pivots are ignored |
| Swing structure | From the last two confirmed highs and lows: HH-HL, LH-LL or mixed |
| Support/resistance | Price-sorted greedy clustering of **all** confirmed swing lows (support) and highs (resistance) in the window. Cluster span ≤ 0.25 × ATR14; level = mean; **strength = number of pivots** |
| Volatility regime | ATR percentile over a 100-candle window: low below the 25th, high above the 75th |
| Price reference | The last **closed** candle's close |

**What support/resistance does not do [V]:**
- no age limit (stated as a limitation in every decision);
- no invalidation after a breach;
- no role reversal: a broken support is not treated as resistance;
- the side is set by pivot type, not by current position.

### 2.3 Market-condition classification (`conditions.py`)

| Dimension | Rule |
|---|---|
| `trend_regime` (core) | **trending** if ADX ≥ 25 and \|slope50\| > 0.25; **ranging** if ADX ≤ 20 and \|slope50\| ≤ 0.25; otherwise **transitional** |
| `directional_bias` (core) | Four votes:<br>• close vs EMA50;<br>• EMA20 vs EMA50;<br>• +DI vs −DI;<br>• slope50 vs ±0.25.<br>**All four** agreeing gives bullish or bearish. A mix of bullish and bearish gives **conflicting**. Otherwise **neutral** |
| `trend_strength` | ADX < 20 weak; < 25 moderate; ≤ 40 strong; > 40 **extended** |
| `momentum` | RSI ≥ 70 overbought; ≤ 30 oversold; otherwise neutral |
| `volatility` | T5 regime (low, normal or high) |
| `location` | Expanded zones `[low − tol, high + tol]` for levels of strength ≥ 2. Context only |
| `swing_structure` | As in §2.2 |

### 2.4 TC1–TC6, vetoes and cautions (`setups.py`)

`direction` = the bias, when it is bullish or bearish.

| Check | Exact rule | Parameter (`DecisionParameters`, experimental, "not tuned or validated") |
|---|---|---|
| **TC1 regime** | `trend_regime == trending`: ADX ≥ 25 and \|slope50\| > 0.25 ATR | `adx_trend_min` 25, `flat_slope_atr` 0.25, `slope_lookback` 5 |
| **TC2 bias** | `directional_bias` is bullish or bearish (all four votes) | `flat_slope_atr` 0.25 |
| **TC3 long term** | Bullish: close > EMA200 **and** EMA50 > EMA200. Bearish: mirrored | `require_ema200_alignment` true |
| **TC4 pullback** | Within the last 5 closed candles (all `tick_observed`), at least one has `abs(low_j − EMA20_j)/ATR_j ≤ 0.25` (bullish) or `abs(high_j − EMA20_j)/ATR_j ≤ 0.25` (bearish). **Absolute** distance: an extreme that pierces EMA20 by more than 0.25 ATR does not count | `pullback_lookback` 5, `touch_tolerance_atr` 0.25 |
| **TC5 resumption** | Latest close > EMA20 (bullish) or < EMA20 (bearish). Nothing else | — |
| **TC6 opposing level** | Select the **nearest** qualifying (strength ≥ 2) opposing level: resistance with `high ≥ close` for bullish, support with `low ≤ close` for bearish. Then call the shared contract `validate_structural_target(direction, reference = close, min_strength 2, ATR, clearance 1.0)`. **Pass** only if the level is valid, entirely beyond the close and **≥ 1.0 ATR** away (raw near-edge distance). **Fail** if there are no levels, no qualifying level, none on that side, the level is wrong-side or inside, the clearance is short, or the evidence is invalid (decision v2, P6.2b.8) | `min_level_strength` 2, `clearance_atr` 1.0 |
| **V1 veto** | Any close in the 5-candle window beyond EMA50 against the direction | — |
| **V2 veto** | Confirmed swing structure fully opposite (LH-LL for bullish), giving **R4** | `veto_on_context_conflict` true |
| **Cautions** (not gates) | `volatility_high`; `momentum_overbought` (bullish) or `momentum_oversold` (bearish); `trend_strength_extended` (ADX > 40) | `adx_extended` 40, RSI 70/30 |

### 2.5 Decision rules (`decision.py`), in order

| Rule | Outcome | When |
|---|---|---|
| **R1** | NO_TRADE | Any of:<br>• the gate fails (provenance P1–P10);<br>• freshness or evaluation time fails;<br>• T4 rejects the window (stale, forming or unknown candle, unexplained gap);<br>• T5 is invalid;<br>• the structure or consistency guard fails |
| **R2** | NO_TRADE | Provisional window: diagnosis only |
| **R3** | NO_TRADE | A core condition is undetermined |
| **R4** | NO_TRADE | Conflicting bias, or the V2 veto |
| **R5** | NO_TRADE | A required setup input is unavailable |
| **R7** | TRADE_CANDIDATE | 6/6 checks pass and no veto. Always `actionable: false` |
| **R6** | MARKET_CONDITION | Otherwise |

Provenance and evidence: every decision carries its inputs, checklist, vetoes, cautions, parameters and limitations, and it is journaled with a deduplicating fingerprint.

### 2.6 Phase 4 interaction (`risk_engine.py`)

- **Intake:** an R7 envelope.
- **Entry:** ask for BUY, bid for SELL.
- **Stop:** `L_last − 0.25·ATR` (BUY) or `H_last + 0.25·ATR` (SELL), rounded away from the entry. The **last confirmed swing** is used, never a pending one.
- **Take-profit:** the **near edge of the TC6-selected level**, revalidated independently with the same contract against the executable entry. Phase 4 never uses another level.
- **Gross check:** gross R:R ≥ 2.
- **Net check:** net R:R ≥ 2 after commission, swap and slippage. Production `COST_TERMS` is empty, so the best possible result is **UNVERIFIED**.
- **Then:** sizing (0.5% per trade), daily limit (2% of min(balance, equity)), margin.
- **Staleness limits:** analysis ≤ 60 s; quotes and account ≤ 10 s.

## 3. What the strategy does well [V]

1. **No look-ahead by construction:** closed candles only, confirmed pivots only, and a `tick_observed` closure required in the pullback window.
2. **Fail-closed data integrity:** provenance P1–P10, freshness, T4 window validation and convergence-gated indicators.
3. **Transparent and deterministic:** every check records observed values, thresholds and evidence IDs. Decisions are reproducible and journaled.
4. **Clean authority split:** T6 classifies (`actionable: false`), and Phase 4 alone constructs and approves. Since P6.2b.8, both stages share one structural-target contract, which removed the "candidate without a target" contradiction.
5. **Coherent trend definition:** regime, bias, long-term alignment, pullback and resumption, with sensible vetoes. The one v2 candidate seen (EURUSD H4) is a textbook-looking bearish continuation.

## 4. Historical opportunity funnel and failure analysis

### 4.1 Funnel: decision v1 population (P6.1; 2026-11-17 to 19; n = 53 records / 41 candles) [H-obs]

| Stage | Count | % (base) |
|---|---:|---|
| Decision records | 53 | 100% |
| R1 data/gate | 6 | 11.3% |
| R2 provisional | 2 | 3.8% |
| R4 conflicting direction | 10 | 18.9% |
| R3 / R5 | 0 | 0% |
| Setups evaluated past the gate (trusted) | 45 | — |
| Directional (TC2 pass) | 14 | 31% of 45 |
| R6 not qualified | 33 | 62.3% of 53 |
| **R7 candidates** | **2** | 3.8% of 53; 14% of directional |
| Reached Phase 4 | 2 | 100% of R7 |
| Phase 4 rejected, `construction/target_structure` | 2 | 100% |
| Reached the reward:risk or cost checks | 0 | — |
| Constructed trades / approved / intents | 0 / 0 / 0 | — |

**Check-level failures** (base: 45 evaluated setups; TC3–TC6 only when directional, n = 14):

| Check | Fail | Base |
|---|---:|---:|
| TC1 regime | **30** | 45 |
| TC2 bias | **31** | 45 |
| TC1 and TC2 together | **30** | 45 |
| TC3 | 0 | 14 |
| TC4 pullback | **12** | 14 |
| TC5 resumption | 4 | 14 |
| TC6 | 0 | 14 (v1 passed "no level") |

### 4.2 Decision v2 population (since P6.2b.8) [H-obs]

- **Candidates:** one known R7, EURUSD H4 bearish (2026-11-20 08:00 candle).
- **Phase 4:** never assessed. No risk request was made.
- **Indicative gross R:R:** 0.92, from the envelope's own values; not a Phase 4 result.
- **Aggregate funnel:** not available. A further journal read was not authorised for this task.
- **Effect of v2 on v1's candidates (interpretation):** under v2, P6.1's two R7s would fail TC6. Their missing target is exactly the case v2 now fails, so they would be R6.

**Do not combine populations:**
- v1 and v2 differ in TC6;
- the P6.1 records are dominated by request-time polling of one pair and timeframe;
- they are not a representative sample of strategy frequency.

### 4.3 Where the failures concentrate

| Area | Finding | Label |
|---|---|---|
| Trend strength and bias (TC1/TC2) | The dominant upstream filter: 30 of 45 fail together | [H-obs] |
| | TC2's slope vote duplicates TC1's slope condition, so once TC2 passes, TC1 adds only ADX ≥ 25 | [V] |
| | All four votes must agree; any one neutral vote gives neutral | [V] |
| | R4 (opposed votes) took 10 of 53 | [H-obs] |
| EMA200 alignment (TC3) | Never failed when directional (0 of 14): largely implied by TC2 in trending markets | [H-obs] |
| Pullback (TC4) | The main setup-stage filter: 12 of 14 directional setups failed | [H-obs] |
| | The **absolute** band means deeper pullbacks that pierce EMA20 are rejected, and so are trends that never return within 0.25 ATR | [V] |
| Continuation (TC5) | 4 of 14 failed | [H-obs] |
| Opposing level (TC6) | v1: 0 fails, by design | [H-obs] |
| | v2: fails without a valid level ≥ 1 ATR away; v2 failure rate unknown | [V] |
| Structural stop and reward:risk | **The binding constraint after qualification** (§5) | [V] |
| | 2 of 2 v1 candidates never reached this stage; 1 of 1 v2 candidate indicates 0.92 | [H-obs] |
| Costs | Always UNVERIFIED in production: empty `COST_TERMS` blocks approval but not construction | [V] |
| Data quality | R1 11.3%. One scheduled `gap_unknown`; five request-time R1 causes unrecorded (T4 codes are not stored) | [H-obs] |
| | The 661-candle window has no peers, so one unexplained gap blocks a timeframe for the window's length | [V] |

**Strategy versus risk engine:** every v1 rejection was either a strategy outcome (R4/R6) or a Phase 4 construction rejection (2). None was a cost or sizing rejection, because none got that far.

### 4.4 Outcome evidence: profitability cannot be assessed [V]

- **Recorded trades:** no constructed trade, approved proposal or shadow intent exists (P6.1: 0/0/0). No completed-trade dataset is in scope.
- **Missing:**
  - entry and exit prices;
  - SL/TP hit outcomes;
  - holding periods;
  - actual spread, commission, slippage and rollover;
  - net P&L;
  - maximum adverse and favourable excursion.
- **Conclusion:** no claim of profitability or unprofitability can be made. Analytical candidates must not be turned into imagined trades.

## 5. Phase 4 feasibility analysis (high priority)

### 5.1 The exact relationship [V]

Work in ATR units, ignoring spread (which only worsens the result):

| Symbol | Meaning |
|---|---|
| `D_t` | Distance from the close to the near edge of the TC6 level (TC6 requires ≥ 1.0) |
| `D_s` | Distance from the close to the last confirmed swing (`H_last` for SELL, `L_last` for BUY) |

```
gross R:R  ≈  D_t / (D_s + 0.25)        (stop = swing ± 0.25 ATR)
1:2 needs     D_t ≥ 2·D_s + 0.5
```

| Confirmed-swing distance `D_s` | Minimum `D_t` for gross 1:2 | Gross R:R at TC6's minimum `D_t` = 1.0 |
|---:|---:|---:|
| 0.00 | 0.50 | 4.00 |
| 0.25 | 1.00 | 2.00 |
| 0.50 | 1.50 | 1.33 |
| 0.75 | 2.00 | 1.00 |
| 1.00 | 2.50 | 0.80 |
| 1.23 (the EURUSD H4 case) | 2.96 | 0.68 (actual `D_t` 1.36 gives **0.92**) |
| 1.50 | 3.50 | 0.57 |

**What this means:**
- **TC6's clearance is not a feasibility measure.** P6.2b.7 showed this synthetically: exactly 1.0 ATR of clearance gave gross 0.41. The table shows it algebraically.
- **TC6 takes the *nearest* qualifying level, and Phase 4 uses that same level.** A candidate is feasible only when the *nearest* opposing structure is more than twice the stop distance away. In a market dense with levels, that is rare.

### 5.2 Why the stop distance is often large: a timing mismatch [V + Hyp]

- **[V] Why the swing is usually old:**
  - TC4 looks for a touch within the last 5 candles, and TC5 fires as soon as the close is back beyond EMA20.
  - The pullback extreme itself becomes a confirmed pivot only 2 candles later.
  - When a candidate qualifies on the touch candle or the one after, Phase 4's stop reference is therefore an **older** swing.
- **[H-obs] The EURUSD H4 case:**
  - the touch candle (04:00, high 1.09896) was the latest candle, so it was still pending;
  - `H_last` was 1.10095 (19 Nov 08:00), giving a stop distance of 1.23 ATR;
  - the pullback high sat about 0.03 ATR from the close.
- **[Hyp] The same setup could become feasible two candles later**, once the pullback pivot confirms, if price has not moved away. Alternatively, a stop referenced to the pullback extreme would change the geometry completely. Both are hypotheses with **opposite risks**:
  - a nearer stop gets hit more often;
  - waiting for confirmation gives a worse entry, or a missed move.

  **No outcome data exists to choose between them.**

### 5.3 Can infeasibility be known before qualification? [V]

Yes, at the analysis snapshot. `D_t`, `D_s` and ATR are all in the T6 envelope, so a **structural feasibility estimate** (gross, at the close, before spread and costs) can be computed by T6 deterministically.

**Constraints:**
- **No gate:** the P6.2b.8 brief excluded a "T6 R:R filter". Any gating use needs an explicit decision.
- **Observability first:** the recommended first step is a **recorded diagnostic** (evidence only, not a gate). That alone would show how many R7s are structurally infeasible, with **no change to qualification**.
- **Phase 4 stays authoritative:** it uses live bid/ask, tick rounding and costs, and an estimate can never approve anything.

## 6. Improvement investigations (A–G)

Each item below gives: the current limitation → why it might matter → alternatives → benefits and downsides → how to test → whether the evidence supports implementation. **No outcome data exists, so no item is currently supported for implementation.** Items marked "supported for investigation" have mechanical or observational grounds.

### A. Trend maturity and momentum

- **Limitation [V]:**
  - ADX > 40 is only a caution;
  - maturity is otherwise ignored: no ADX direction, no RSI trend, no displacement from EMA50;
  - ADX is not a direction measure.
- **Why it might matter [Hyp]:** a late-trend pullback may be exhaustion rather than continuation. Equally, high ADX may simply mean a strong trend; **high ADX is not evidence of a bad trade.**
- **Alternatives:**
  - ADX slope over N candles (rising, flat or falling) to separate "strong and building" from "strong and fading";
  - RSI regime, for example staying above 40 in bullish trends;
  - |close − EMA50| / ATR displacement;
  - EMA50 slope deceleration.
- **Benefits:** may separate healthy continuation from exhaustion.
- **Downsides:** more parameters, overfitting risk, and fewer candidates in an already tiny funnel.
- **Test:** a single-variable variant against the baseline, outcome-labelled offline (§7); report by ADX band.
- **Evidence:** one extended-trend candidate (EURUSD H4), outcome unknown. **Not supported yet; low-medium priority.**

### B. Pullback quality

- **Limitation [V]:**
  - TC4 is a proximity test with an absolute ±0.25 ATR band around EMA20 at any of the last 5 candles;
  - it does not measure depth, duration, counter-momentum or structure;
  - deeper pullbacks (between EMA20 and EMA50) are rejected unless some candle sits in the band, while a candle merely drifting near EMA20 passes.
- **Why it might matter:** TC4 is the main setup-stage filter (12 of 14 failures) [H-obs]. It may reject good pullbacks and accept poor ones [Hyp].
- **Alternatives:**
  - a one-sided band (touch or penetration up to X ATR, with V1 still guarding EMA50);
  - pullback depth in ATR from the recent extreme;
  - duration in candles;
  - counter-candle structure;
  - RSI retracement;
  - EMA20 respect (closes held beyond EMA20).
- **Benefits:** a better-defined pullback, and possibly a nearer and more meaningful pullback swing for the stop (links to C and E).
- **Downsides:** loosening raises frequency and noise, and each measure adds a parameter.
- **Test:** one variant at a time against the baseline; measure qualification, feasibility (§5) and outcomes.
- **Evidence:** observational only. **Supported for investigation; medium priority.**

### C. Reward:risk feasibility (high priority)

- **Limitation [V]:**
  - TC6 clearance is ≥ 1 ATR to the *nearest* level, while Phase 4 needs `D_t ≥ 2·D_s + 0.5`;
  - the stop reference is the last *confirmed* swing, often older than the pullback (§5).
- **Why it matters:** this most likely explains why candidates do not become trades [V + H-obs: 0.92, and 0.41 synthetic].
- **Alternatives (Phase 4 rules unchanged throughout):**
  1. Record `D_s`, `D_t` and the implied structural gross R:R in T6 evidence. Observability only.
  2. Measure how often R7s are infeasible, and why (stop too far or target too near).
  3. Only then consider a preliminary, non-authoritative feasibility check. **This needs an explicit decision, because P6.2b.8 excluded T6 R:R filtering.**
  4. Research the timing question (§5.2): evaluate whether waiting for pullback-pivot confirmation changes feasibility and outcomes.
  5. Separately, and only with outcome evidence and explicit approval, research whether the pullback extreme is a valid structural stop reference. **This must never be a silent stop shortening.**
- **Benefits:** honest candidate counts, fewer pointless Phase 4 rejections, and a clear diagnosis.
- **Downsides:**
  - a feasibility gate could hide candidates from research, which is why the diagnostic should come first;
  - stop-reference changes alter the risk profile.
- **Test:** replay with outcome labelling; compare the baseline with each variant; report the share of infeasible candidates.
- **Evidence:** mechanical [V] plus 2 observations. **Strongly supported for investigation, with the diagnostic first.**

### D. Volatility and remaining movement

- **Limitation [V]:**
  - volatility is a caution only (high);
  - low volatility is not considered;
  - distances are in ATR, while costs are in price.
- **Why it might matter [Hyp]:**
  - in low-ATR regimes, spread and costs are a larger share of the reward, so net 1:2 becomes harder;
  - in compressed markets, "room to the next level" may be large in ATR but small in pips.
- **Alternatives:**
  - an ATR percentile band;
  - spread/ATR or cost/ATR ratios as diagnostics;
  - recent ATR expansion or contraction;
  - `D_t` in pips against the cost scenario.
- **Benefits:** anticipates net-R:R failures once costs are verified.
- **Downsides:** depends on cost evidence that does not exist yet (empty `COST_TERMS`).
- **Test:** cost-sensitivity analysis in a replay, by volatility regime.
- **Evidence:** none observed; production costs are unverified. **Medium-low priority.** It becomes relevant when cost evidence exists.

### E. Entry timing and confirmation

- **Limitation [V]:**
  - TC5 is only "close back beyond EMA20";
  - qualification can occur on the touch candle itself, before the pullback swing is confirmed (§5.2).
- **Why it might matter [Hyp]:** confirmation after the pullback (a swing break, or a close beyond the prior candle's extreme) could improve signal quality **and** change the stop geometry.
- **Alternatives:**
  - a close beyond the previous candle's high or low;
  - a short-term swing break;
  - a body/ATR threshold;
  - momentum confirmation;
  - requiring the pullback pivot to be confirmed.
- **Benefits:** possibly better entries, and stops nearer the pullback structure.
- **Downsides:** later entries, smaller remaining reward and fewer candidates. **The effects interact with C, so test them separately, never combined.**
- **Test:** single-variant replay with outcomes; compare candidate count, feasibility and net R.
- **Evidence:** mechanical link to C [V]. **Promising; medium priority.**

### F. Higher-timeframe confirmation

- **Limitation [V]:** single timeframe only (a stated limitation).
- **Why it might matter [Hyp]:** fewer counter-trend false signals.
- **Alternatives:** H1 entries with H4 bias alignment; H4 with D1.
- **Benefits:** possibly fewer false signals.
- **Downsides:**
  - fewer candidates in an already tiny funnel;
  - D1 needs 661 D1 candles (about 2.6 years), D1 has **never** been evaluated in production, and cent-symbol D1 depth is unverified;
  - the extra data dependency enlarges the R1 surface.
- **Test:** a later experimental variant, after the baseline replay.
- **Evidence:** none. **Low priority / experimental.**

### G. Structural-level quality

- **Limitation [V]:**
  - strength = pivot count within 0.25 ATR across all 661 candles;
  - no age or recency weighting;
  - no breach invalidation;
  - **no role reversal:** a broken support above price is ignored as resistance for a bullish setup;
  - the nearest qualifying level is always chosen;
  - zone width is not considered.
- **Why it might matter [Hyp]:**
  - TC6 may overstate clearance by ignoring a nearer broken level that will act as an obstacle;
  - it may choose a stale level as the target;
  - in dense structure, the nearest level is often too close for 1:2.
- **Alternatives (the contract is kept; only level construction and selection would be researched):**
  - breach invalidation;
  - role reversal, as research question RQ-BR-4;
  - recency and age;
  - number of touches;
  - zone width.
- **Benefits:** more realistic targets and obstacles.
- **Downsides:** complexity and overfitting. Selecting farther levels raises reward but lowers hit probability, which needs outcomes to judge.
- **Test:** replay comparing level variants on feasibility and target-hit outcomes.
- **Evidence:** mechanical [V]. **Supported for investigation; medium priority** (breach and role reversal first; multi-factor scoring is low priority).

## 7. Experimental evaluation methodology [Rec]

1. **Baseline first:**
   - replay the archived bars (the Parquet archive; **needs approval**) through the **unchanged** T1–T6 and Phase 4 pipeline, for all 9 symbol/timeframe combinations;
   - record R1–R7 frequencies, per-check failures, TC6 evidence IDs, `D_s`/`D_t`/implied R:R and Phase 4 outcomes.
2. **Outcome labelling:**
   - for each constructed trade, walk forward on later closed candles to the first SL or TP hit;
   - conservative rules: if both are hit within one candle, count the SL first; apply spread at entry; set a maximum holding period;
   - record MAE/MFE.
   - This is a backtest phase and needs its own approval.
3. **One modification at a time:** baseline against a single variant, with identical data and costs.
4. **Splits fixed in advance:**
   - training versus out-of-sample periods recorded before testing, with walk-forward windows;
   - no re-tuning on the test set;
   - one recorded hypothesis per variant.
5. **Bias protection:**
   - **look-ahead:** confirmed pivots only, closed candles only, indicators computed per prefix (a prefix-invariance test);
   - **data leakage:** no future levels and no full-window statistics at evaluation time;
   - **survivorship:** fixed instrument list;
   - **overfitting:** a parameter-count budget, penalising variants that add filters without out-of-sample gain.
6. **Cost sensitivity:** zero-cost only as a labelled reference; otherwise conservative spread, commission, slippage and swap scenarios. Report net figures.
7. **Metrics:**

   | Metric | Purpose |
   |---|---|
   | Candidate frequency; qualification rate | How often the strategy fires |
   | Structural-feasibility rate; Phase 4 construction and acceptance rates | How often candidates become trades |
   | Win rate (genuine outcomes only); average net R; net expectancy | Trade quality |
   | Profit factor; maximum drawdown | Risk and return |
   | All of the above by symbol, timeframe and regime | Robustness |
   | Sample sizes with confidence intervals | Statistical uncertainty; results below the minimum sample (open question RQ-G-1) are labelled inconclusive |

   **Qualification rate is never a proxy for profitability.**

## 8. Prioritised recommendations

The full register, with validation criteria, is in `docs/JOHANNA_TREND_CONTINUATION_IMPROVEMENT_REGISTER.md`.

**1. Strongly justified investigations**
- **TC-I1:** record structural-feasibility evidence (`D_s`, `D_t`, implied gross R:R) in T6. Observability only.
- **TC-I2:** baseline offline replay of the unchanged pipeline over all 9 combinations (needs data-access approval).
- **TC-I3:** persist the missing evidence (TC6 evidence ID, T4 reason codes) for future funnels.
- **TC-I4:** research the stop-reference timing mismatch (confirmed swing against pullback extreme; waiting for confirmation). Research only; any Phase 4 change needs explicit approval and outcome evidence.

**2. Promising but unverified**
- **TC-I5:** pullback definition (one-sided band, depth, duration).
- **TC-I6:** level construction (breach invalidation, role reversal, recency).
- **TC-I7:** entry confirmation alternatives.
- **TC-I8:** strictness of TC1/TC2 (slope redundancy; four of four votes).
- **TC-I9:** volatility, cost and remaining-move diagnostics (after cost evidence exists).

**3. Low priority or potentially overcomplicated**
- **TC-I10:** trend-maturity signals beyond the ADX caution.
- **TC-I11:** higher-timeframe confirmation.
- **TC-I12:** multi-factor level scoring.
- **TC-I13:** stacking several new filters together (explicitly not recommended).

## 9. Evidence gaps (what would change these conclusions)

1. A representative, decision-v2 R1–R7 and per-check distribution across all 9 combinations. Sources: an offline replay, or the scheduler running (your decision).
2. Structural-feasibility measurements (`D_s`, `D_t`) for real candidates.
3. Any outcome data: trades, or labelled simulated outcomes with conservative costs.
4. Verified cost evidence (`COST_TERMS` is empty), which is needed for net feasibility.
5. T4 reason codes and TC6 evidence IDs in the journal, which are not stored today.
6. Cent-symbol D1 history depth for the 661-candle window.

## 10. Read-only confirmation

- **Read:**
  - `src/` (analysis, risk engine, decision journal);
  - `docs/` (P6, P6.1, P6.2b.7 and the EURUSD H4 review, plus the strategy register);
  - the supplied candidate values already reported in `docs/EURUSD_H4_PHASE4_ASSESSMENT_REVIEW.md`.
- **Not accessed:** `data/`, the journal, the archive, keys, backups, WAL/SHM files, MT5, the broker and the backend. This task read no production data.
- **Not done:** no code, test, configuration or parameter change; no Git; no backtest, replay, proposal or new candidate.
- **Calculations:** the only calculations are the algebra in §5 and arithmetic on values already present in reports.
- **Created:** this document and the improvement register.
