# Phase 6 ML meta-model: readiness assessment and research specification

> **Document status (added when filed):** delivered in the Claude session of 2026-12-09 and filed unchanged below this note (the two closing session lines, an offer to save the document and a note on the running regression, have been omitted). **Research and specification only: implementation, training and data collection are not authorised.** No model was trained, no dataset created, no source, test or configuration changed, and no MT5, production data or external provider was accessed. In the repository, "Phase 6" has meant the Gemini design (`docs/PHASE_6_GEMINI_*`); redefining it is owner decision D-ML-1 below.

Written for: you, deciding whether and how to start ML research, and anyone who will review the programme. Facts checked against the repository are marked **[V]**; proposals, assumptions and open questions are labelled as such.

## 1. Readiness verdict

**Not ready to train or evaluate any model. Ready only for Phase 6.1–6.2 design work, which is documentation.**

Four preconditions are missing, and none can be worked around:

1. **No M15 history** for EURUSDc, GBPUSDc or USDJPYc. **[V]** The only converted research dataset is EURUSDc H1 (`M15_HISTORICAL_DATA_AVAILABILITY_REPORT.md` §1). Broker history depth is unknown.
2. **The replay can't produce the candidates.** It supports only `trend_continuation` (`replay/config.py:143` rejects any other strategy) and only H1/H4/D1 (`REPLAY_TIMEFRAMES`, `replay/dataset.py:26`). **[V]** BR1, RR3 and LS1 have no historical candidate generator, and nothing runs on M15.
3. **No unfiltered baseline exists.** The TC-I2 baseline replay has never been run (outstanding-work register, row 12). **[V]** An ML filter can't be judged without the "strategies without ML" result it must beat.
4. **No historical ask prices or verified spread series.** **[V]** Bars are bid OHLC; `spread_points` isn't verified as a complete series. Costs are gross-only until research cost assumptions are set (`replay/metrics.py`). Production `COST_TERMS` is empty, and that is not something Phase 6 should change.

**Roadmap:** in the repository, "Phase 6" means the Gemini design (`PHASE_6_GEMINI_*`), which is deferred until Phase 7 is accepted. Redefining Phase 6 as an ML meta-model is your decision (D-ML-1).

## 2. Existing architecture findings [V]

| Area | What exists | Use for ML |
|---|---|---|
| Strategy results | `analysis/strategy_contract.py`: one shape for all four strategies. Contents:<br>• `setup_status` (qualified, not_qualified, not_applicable, not_evaluable);<br>• `evidence` checks with observed value, threshold and candle time;<br>• `events`, `structure_reference`, `selected_level`, `reason_codes`.<br>`STRATEGY_IDS` names the four strategies | The richest source of strategy-specific features (observed value against threshold per check) |
| Decision records | `analysis/strategy_records.py`: `decision_record`, `validate_decision_record`, `EVIDENCE_KEYS`, `DECISION_RECORD_VERSION = 1` | A canonical per-strategy record to key features on |
| Market features | `analysis/features.py` `compute_features` (ATR, EMA, swings, levels, zones, clearance); `market_states.py` (authoritative state vocabulary); `sessions.py` (scheduled closures, rollover window) | Market, regime and session features at decision time |
| Coordinator and ranking | `strategy_coordination.py` (coordinator v2, no voting, `EVALUATION_INCOMPLETE`); `opportunities.py` `rank`, `RANKING_RULE`, classifications (ACTIONABLE, UNVERIFIED_RESEARCH and others) | The ML score must never become a tie-breaker in the rule without a deliberate change; the ranking rule today is explicit and deterministic |
| Risk Engine | `risk_engine.py` (version 9): gross and net reward:risk, stop and target construction, cost-inclusive sizing | Source of reward:risk and stop-distance features; **authority that ML can't touch** |
| Lower-only precedent | `risk_allocation.py` → `risk_engine.apply_allocation`: "an allocation can reject or leave unverified, never approve" | **The model for how a veto must be applied** |
| Final decision | `final_decision.resolve`: can only keep or lower permission | The natural enforcement point for a later veto |
| Journaling | Append-only journal with audit chain; `decision_journal.py`; decision-cycle v7 tables (staged) | Where ML predictions would be recorded |
| Replay | `replay/runner.py` (causal: only candles ≤ i), `simulation.py`, `assessment.py`, `periods.py` (strict boundaries), `metrics.py`, `identity.py` (fingerprint), the registry (mandatory development registration, out-of-sample claims) | **The label generator and the evaluation harness**, once extended to M15 and all four strategies |
| Intelligence placeholder | `domain/intelligence.py`: `IntelligenceService.analyze(AnalysisRequest) → AnalysisResult(summary, model, confidence)`. The only implementation, `UnimplementedIntelligenceService` ("gemini_intelligence"), refuses | A free-text, Gemini-shaped contract. **Not suitable** for a numeric candidate classifier. Reusing it would mix two different contracts |
| Feature flags | `integrations.gemini_enabled` feeds the placeholder; execution is hard-disabled in `autonomy.py` | No ML flag exists; one would be needed |
| Dependencies | Runtime: `pyarrow`, `tzdata` only; numpy is a dev and MT5 dependency (`pyproject.toml`) | No ML library is present; adding one is a decision (D-ML-5) |

## 3. Recommended architecture (proposal)

- **Shape:** a pure, versioned `CandidateQualityModel` contract, new and separate from `IntelligenceService`:
  - **Input:** a feature vector built only from the decision-time snapshot, the strategy result and the Risk Engine construction.
  - **Output:** `{score, calibrated_probability, decision: RETAIN | VETO | UNCERTAIN, threshold, model_version, feature_set_version, input_fingerprint, reasons}`.
- **Placement:**
  - **Stage 1 (shadow):** annotate each opportunity record after `build_opportunity_set`. It has no effect on any decision and is stored in the journal.
  - **Stage 2 (enforce, only after acceptance):** a lower-only restriction applied like allocation and calendar restrictions. A VETO can turn ACTIONABLE into REJECT (reason `ML_VETO`); UNCERTAIN leaves the decision unchanged or lowers it, per D-ML-4.
- **Why not before the coordinator, as section 3 of your brief proposes:**
  - It would change which candidate the coordinator prefers, and so which candidate the Risk Engine assesses.
  - It would breach the frozen coordinator v2 and feature contract v1 (`JOHANNA_PHASE2_DAY8_ACCEPTANCE.md` §3).
  - Applying it after the Risk Engine keeps every gate intact and makes "ML never approves" structural.
  - Selection among simultaneous candidates can still be studied offline, and adopted later through contract change control.
- **Fallback:** if the model is unavailable, errors, or the feature set is incomplete, mismatched or out of distribution, the deterministic pathway stays unchanged, with a recorded `ML_UNAVAILABLE`. A veto from a broken model is impossible by construction.

## 4. Data and labelling feasibility

**Features (proposal; full per-feature specification is the Phase 6.1 deliverable):**

| Group | Available today, causal at decision time | Needs future data or work | Look-ahead risk |
|---|---|---|---|
| Market | ATR14, EMA relations, swing sequence, level distances in ATR, candle body/wick ratios, returns over N candles (`compute_features`, window semantics C-WINDOW-2) | Multi-timeframe features: H4 context exists live (`htf_context`) but not in replay | Low if computed from the replay's own snapshot. EMA window dependence (L-P2) must match live |
| Strategy | Strategy ID, direction, every evidence check's observed value and threshold margin, reason codes; Risk Engine gross reward:risk, stop and target distance in ATR; rank position | Strategy "confidence": none exists, and none should be invented | Low (built at decision time) |
| Market condition | Session and weekday from the bar time, scheduled closure and rollover window (`sessions.py`), state vocabulary (`market_states.py`) | **Spread history** (not verified); **calendar history** (only the live cache; no archive) | Calendar features must use only events published before the decision |
| Instrument | Symbol ID, ATR-normalised volatility, currency exposure | Historical correlation (`correlation.py` is a live H1 service) | Low |

**Labels (recommendation):**
- **Primary label:** the outcome of the strategy's *own* trade as simulated by `replay/simulation.py`. Binary: the target before the stop, within the strategy's holding horizon. This is a triple-barrier label whose barriers are the Risk Engine's stop and target, not arbitrary ones.
- **What the existing simulator already handles [V]:**
  - entry at the next candle open (BUY at the ask);
  - exits on the closing side;
  - a gap through the stop or target leaves the trade unfilled;
  - the stop is assumed first when the stop and target fall in the same candle;
  - trades still open at the end are kept as **censored**, never wins or losses.
- **Secondary target (for evaluation, not training at first):** the net R-multiple under explicit research cost assumption sets (spread, commission, swap, slippage). This is never production `COST_TERMS`.
- **Limitations:**
  - **Same-candle ambiguity** biases toward losses on M15 when ranges are wide. It's measurable as a share of outcomes, and if it is large the label needs M1 or tick data.
  - **Ask prices are approximated** from bid plus an assumed spread.
  - **Censored outcomes** are excluded from classification but reported (risk of survivorship bias).
  - **Holiday rollovers** aren't modelled.
  - **Horizon:** the holding period is open (holding-period research specification), so the label's time limit is itself a research decision.

**Sample size (estimate, assumption):** about 10 years × 3 symbols of M15 is roughly 750,000 candles. Candidate frequency per strategy is **unknown**; it must be measured by replay first. As a rule of thumb, logistic regression with about 20 features needs at least 10–20 outcomes per feature in the minority class, so several hundred to about 1,000 completed outcomes per pooled model. Out-of-sample and walk-forward evaluation need about 2,000 or more in total. If candidates are rare (dozens a year per strategy), per-strategy models are infeasible and only a pooled model can be tested.

## 5. Model evaluation priorities

| Model | Verdict | Reason |
|---|---|---|
| Logistic regression | **Required baseline** | Interpretable, calibrates well, works with small samples |
| Gradient boosting (LightGBM *or* XGBoost, one) | **Primary candidate** | Nonlinear, handles mixed features. Evaluating both adds little; pick by dependency footprint and determinism |
| Random forest | Optional | Usually dominated by boosting; useful only as a robustness check |
| LSTM, Temporal Fusion Transformer | **Not justified at the expected sample size** | Thousands of labelled events, not millions. High overfitting risk, poor calibration, harder to reproduce. Revisit only if classical models show a real, stable gain *and* data grows by an order of magnitude |
| Chronos | **Not suitable as the meta-model** | It forecasts price series; it doesn't classify candidate quality. At most a candidate *feature generator* (forecast uncertainty), evaluated as an ablation; heavy compute and versioning burden |

## 6. Time-series validation design

- **Partitions:** a development period (walk-forward inside it), a validation period, and a **final untouched out-of-sample period** registered beforehand through the existing replay registry (mandatory development registration, single out-of-sample claim, `JOHANNA_OOS_REGISTRATION_REPORT.md`).
- **Walk-forward:** expanding window as the primary method, rolling window as a sensitivity check.
- **Purging and embargo:**
  - Drop training events whose label horizon overlaps the test fold's start.
  - Embargo at least one maximum holding horizon after each test fold.
  - Never let one strategy's event and another's on the same candle fall on both sides of a boundary.
- **Leakage controls:**
  - Every feature is computed by the replay from candles ≤ i only.
  - The feature-set version is part of the identity fingerprint.
  - Hyperparameters and thresholds are tuned only inside the development folds.
  - The threshold is frozen before the out-of-sample run.
  - Calendar features use publication time.
- **Breakdowns:** by instrument, strategy, direction, regime (state vocabulary) and year. These are reported, not tuned on; many will be under-powered and must say so.
- **Kept separate:** training, validation, out-of-sample, shadow (forward, live data, no effect) and live. Each is reported on its own, never pooled.

## 7. Evaluation metrics and what counts as an improvement

- **Predictive:** ROC-AUC and PR-AUC with bootstrap confidence intervals, Brier score, log loss, calibration curves (reliability and expected calibration error). Precision and recall at the frozen threshold.
- **Trading** (on identical candidates, periods and cost assumptions):
  - net expectancy in R, profit factor, maximum drawdown;
  - trade count and frequency;
  - win/loss distribution;
  - each against **the unfiltered strategies**.
- **Control for "just trading less":** compare the filter against **random filters with the same rejection rate** (a permutation baseline) and against the simplest rule filter (for example, minimum reward:risk). An improvement must beat both.
- **Statistically meaningful:** the bootstrap confidence interval of out-of-sample net expectancy difference against the baseline excludes zero, with stability across walk-forward folds and no single symbol or year driving it.
- **Practically meaningful:** a pre-registered minimum effect, for example +0.1 R per trade net under conservative costs. That threshold is your decision (D-ML-3).
- **Operational:** inference latency well inside the decision window; availability; missing-feature rate; reproducibility (same inputs and version give an identical score).

## 8. Integration and safety design

- **Guarantees by construction:**
  - The model is placed after the Risk Engine and applied lower-only, like `apply_allocation`.
  - Its output type has no "approve" value.
  - It never sees or returns prices, volumes or stop/target levels.
  - Cost and data-quality gates run before it and can't be skipped.
- **Audit record per prediction:**
  - model version and feature-set version;
  - input fingerprint;
  - prediction time;
  - score and calibrated probability;
  - threshold and decision;
  - fallback reason, if any.
  It is stored next to the opportunity in the decision-cycle journal (needs v7, then a schema addition).
- **Versioning:** the model artefact is hashed and registered like a replay configuration. The model version is part of the decision identity, as `RISK_ENGINE_VERSION` is.
- **Monitoring:** feature distribution shift (population stability per feature), score drift, calibration decay on resolved shadow outcomes, and an automatic fallback to the deterministic path when drift exceeds limits.
- **Explainability:** coefficients for the logistic model; SHAP (TreeSHAP) for boosting; a top-reasons list on each veto.

## 9. Research roadmap and dependencies

| Phase | Work | Depends on |
|---|---|---|
| 6.1 | Per-feature specification (definition, source, lookback, availability time, missing handling, look-ahead assessment, instrument applicability); label specification; this architecture | None (**can start now, documentation only**) |
| 6.2 | Candidate dataset schema (one row per strategy candidate, keyed by the replay identity); label generator design; leakage controls | 6.1 |
| Pre-A | **M15 history** for the three symbols (MT5 export; D-EV items; D11/D12) | Your authorisation |
| Pre-B | **Replay extended to M15 and to BR1, RR3, LS1** (a source change with tests and review) | Pre-A for real data; synthetic first |
| Pre-C | **Unfiltered baseline replay** per strategy and symbol, registered, under research cost assumption sets | Pre-A, Pre-B, D6 plan |
| 6.3 | Logistic regression and one boosting model; walk-forward; ablations | Pre-C; D-ML-5 (libraries) |
| 6.4 | Advanced models, **only if** 6.3 shows a stable out-of-sample gain and data is sufficient | 6.3 results |
| 6.5 | The single pre-registered out-of-sample evaluation against the baseline and the random-filter control | 6.3/6.4 |
| 6.6 | Shadow integration: annotation only, journaled, monitored, at least several months of forward outcomes before any enforcement | 6.5 acceptance, autonomous baseline (W1/W2), v7 |

## 10. Acceptance criteria (proposal)

1. **Data and identity:** M15 datasets for all three symbols pass the quality and reproducibility checks. Candidate generation is reproducible (identical fingerprints on re-run).
2. **Baseline first:** unfiltered baseline results are registered before any model sees the out-of-sample period.
3. **Model beats both controls out of sample:** the chosen model beats the unfiltered baseline *and* the same-rate random filter. It must meet the agreed minimum net effect, with the bootstrap interval excluding zero, under conservative costs, and stay stable across folds and symbols.
4. **Calibration:** expected calibration error is within an agreed limit out of sample.
5. **Safety tests:** prove there is no approval path, fallback works on every failure mode, and decisions are identical to the deterministic path when the model is off.
6. **Shadow period:** completed, with drift and calibration monitored; then your explicit approval before enforcement.

## 11. Decisions required from you

- **D-ML-1:** redefine "Phase 6" from Gemini to the ML meta-model, or number it separately. Confirm its place after the live baseline (W1–W12) and Phase 7.
- **D-ML-2:** placement. Shadow annotation after the Risk Engine, with later lower-only enforcement at the final decision (recommended), or pre-coordinator selection (needs a frozen-contract change).
- **D-ML-3:** the minimum practically meaningful improvement and the cost assumption sets used for evaluation.
- **D-ML-4:** whether UNCERTAIN leaves the decision unchanged or lowers it to WAIT or NO_TRADE.
- **D-ML-5:** adding ML dependencies (for example scikit-learn and one boosting library), and where training runs. Determinism and pinning are required.
- **Data:** authorising the M15 history export, and extending the replay to M15 and all four strategies.
- **Label horizon:** tied to the holding-period research decision.

## 12. Safe to defer

- Deep-learning and foundation models (LSTM, Temporal Fusion Transformer, Chronos).
- Per-strategy and per-regime models (unless data proves sufficient).
- Calendar-history and spread-history features (need new collection).
- Pre-coordinator selection.
- Online retraining.
- External explainability dashboards.
- Any enforcement mode.

**Nothing was changed for this assessment.**
