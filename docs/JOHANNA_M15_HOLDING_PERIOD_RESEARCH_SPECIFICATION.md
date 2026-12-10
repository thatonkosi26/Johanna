# Johanna — M15 Holding-Period Research Specification

**Prepared:** 2026-12-07  
**Status:** Proposed for review. This specification does not authorize data acquisition, conversion, experiment registration, replay, out-of-sample claims, cost approval, or implementation.  
**Research question:** What are the observed M15 holding-duration distributions for independently evaluated TC2, BR1, RR3, and LS1 hypothetical positions on EURUSDc, GBPUSDc, and USDJPYc?

## 1. Scope and estimand

The initial study evaluates each strategy independently on each instrument. It estimates the distribution of elapsed time from a simulated entry to a price-based stop or target exit under the strategy and Risk Engine construction rules fixed for the experiment. It does not estimate a universal M15 holding value, determine an expiry rule, validate profitability, or approve a production swap-cost assumption.

The research unit is one independently generated strategy candidate that passes the fixed offline construction checks and receives a simulated entry under the prespecified entry rule. Coordinator preference is not part of this initial estimand. A candidate rejected by construction, unavailable, untrusted, or not qualified is not a trade observation. Entry and exit rules must be frozen before any evaluation results are inspected.

An M15 timeframe does not imply a 15-minute holding period. The study adds no time-based exit and imposes no arbitrary maximum holding duration. Simulated positions remain open until a modeled stop/target exit or the end of usable data/period, where they are censored.

### 1.1 Strategy/instrument experiment matrix

Strategy IDs and current versions are shown for traceability. A version or parameter change before registration requires a new experiment identity. The current readiness audit reports no usable M15 history for these combinations; therefore all cells are blocked pending data and replay approvals.

| Strategy | Current ID/version | EURUSDc | GBPUSDc | USDJPYc |
|---|---|---|---|---|
| TC2 | `trend_continuation@v2` | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable |
| BR1 | `breakout_retest@v1` | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable |
| RR3 | `range_reversal@v3` (v2 reproducible) | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable |
| LS1 | `liquidity_sweep_reversal@v1` | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable | Blocked: M15 dataset unavailable |

Do not pool strategy or instrument cells to meet a sample threshold. A cell with insufficient data or trades remains insufficient.

## 2. Historical data requirements

### 2.1 Required dataset

For each of the three exact Exness Standard Cent symbols, provide native M15 OHLC history with:

- exact broker symbol (`EURUSDc`, `GBPUSDc`, or `USDJPYc`) and verified broker/source provenance;
- UTC candle **open** timestamps, with the source timestamp convention and timezone documented and independently checked;
- bid OHLC convention documented; prices finite and positive, with internally consistent highs/lows;
- strictly increasing, unique timestamps aligned to M15 boundaries;
- source file hashes, conversion rule/version, row counts, first/last candle times, and immutable data-quality/exclusion report;
- spread fields preserved if supplied, together with their units, source meaning, and quality. A field named `spread_points` is not assumed to be executable bid/ask evidence until its semantics are verified.

Do not resample other timeframes, fill missing candles, shift timestamps to make them align, or combine symbols, brokers, or price feeds. Any timezone conversion must be an explicit, separately reviewed transformation that preserves source timestamps and provenance.

### 2.2 Coverage proposal and justification

The period is **not approved or frozen**. Proposed coverage for review is source history from 2016-01-01 UTC through the last complete calendar month available at a preregistered data freeze. The long span is intended to include multiple volatility and market regimes and to permit separate development/mechanics and untouched evaluation windows. It is a target, not a claim that the broker has supplied this history.

The existing H1 protocol uses development decision times `[2019-01-01, 2023-09-01)` and out-of-sample decision times `[2023-09-01, 2026-11-01)`. These may be considered as calendar anchors for M15, but are **not automatically accepted for M15**. The M15 period, freeze date, warm-up boundary, and whether the existing split is suitable for the duration estimand require explicit decision and protocol acceptance before registration.

At least 661 valid prior M15 candles are needed before the first decision under the current feature contract (`required_candles() == 661`). Warm-up candles may initialize features but are not evaluated as decisions. No H4 bars are required in the initial independent-strategy runs because current M15 H4 information is context-only and is not used by strategy decisions. If a later research variant uses H4 context, it must be separately specified, causally aligned, and fingerprinted; it must not be merged into the initial result.

### 2.3 Minimum quality checks

Before a cell is replayable, its dataset must pass all of the following:

1. Exact symbol, broker/source, bar side, UTC basis, timestamp convention, and conversion provenance are established.
2. Timestamps parse as aware UTC, align to 15-minute boundaries, are strictly increasing and unique; no silent correction is permitted.
3. OHLC values are finite, positive, and satisfy `low <= min(open, close) <= max(open, close) <= high`.
4. First/last coverage and the 661-candle warm-up are present for every evaluation period.
5. Weekend/known market closures are classified separately from unexplained missing data. Gaps are reported, never filled.
6. Every unexplained gap affecting a strategy decision window is passed through the existing causal/data-quality checks and its effect is attributed. A gap encountered while a position is open is treated as lifecycle uncertainty (see §4.2), not as proof that no exit occurred.
7. Invalid rows and exclusions are enumerated with reasons. No arbitrary missingness threshold is adopted after inspecting results; any acceptable threshold or flag must be frozen in the approved protocol.
8. Dataset validation report and exact content fingerprint are stored with the experiment.

The current readiness audit says M15 history depth on the cent symbols has not been checked, and the existing converter/inspector does not support M15. Short market-hours spread captures are not substitutes for continuous M15 OHLC history.

## 3. Independent strategy replay methodology

### 3.1 Signal generation and causal boundary

At each eligible M15 candle close, construct the same closed-candle context the live analysis pipeline would have had at that instant. Evaluate TC2, BR1, RR3, and LS1 independently using their registered strategy versions and parameter fingerprints. Each strategy sees only data timestamped at or before that decision close. A strategy's result, including non-qualified, not-applicable, not-evaluable, and qualified outcomes, is retained separately.

Do not call the coordinator to select which strategy's signal enters this study. A separate coordinator experiment, if later requested, must be separately registered and reported.

### 3.2 Entry and position construction

For comparability with the existing offline replay convention, a qualified, constructible candidate enters at the next M15 candle open, the first modeled price after the decision. BUY entry uses ask; SELL entry uses bid. If the next candle is absent, beyond the allowed period, or the first executable price is already beyond the proposed stop/target, record the opportunity as no-entry/unfilled, not as a completed trade.

Use the existing strategy-specific Phase 4 proposal path where it is available. Offline replay must validate each strategy result against its contract and construct the structural stop and opposing-level target using the existing Risk Engine rules, including the configured ATR buffer and minimum reward:risk test. The current `replay.assessment` is TC-specific; equivalent BR1/RR3/LS1 assessment adapters are required and must be checked against the live proposal construction rules. If a strategy result cannot be mapped to an auditable stop and target without inventing a rule, it is not simulated; record the reason and block acceptance for that strategy.

Do not simulate live account sizing, margin, balances, or account-dependent limits. Do not use experiment cost assumptions to change candidate ranking or strategy eligibility. The study estimates duration conditional on the frozen candidate/construction rules; cost feasibility is a separate analysis.

### 3.3 Independent position streams and repeated signals

Maintain one hypothetical position stream for each strategy × instrument cell. Simultaneous candidates from different strategies may each create hypothetical trades because these are independent estimands, not one portfolio. They must not be presented as jointly executable or portfolio performance.

Within a cell, only one simulated position may be open at a time. Signals from that strategy while its position is open are recorded as skipped due to an open position. After closure, a later qualified candidate may open a new simulated position. Preserve candidate IDs and setup/episode references so repeated signals can be audited. Opportunity-episode grouping rules E-1 to E-7 remain unresolved in the empirical-validation register; a confirmatory study must freeze a rule for repeat signals before results are inspected. Do not tune the grouping rule to alter duration distributions.

### 3.4 Stop/target execution

Bars are bid OHLC. A spread model is required to reconstruct ask-side prices and executable sides; do not silently assume zero spread for a holding-duration baseline. Preferred input is trustworthy historical bid/ask (or a validated per-bar spread series with known semantics). If unavailable, a separately identified scenario run may use a fixed or time-bucketed spread assumption with explicit source and sensitivity analysis. Market-hours quote captures can inform only the times and conditions actually sampled; they cannot establish historical spread for all years.

Use the existing conservative OHLC conventions unless a separately approved protocol replaces them:

- BUY positions enter at ask and exit/trigger on bid; SELL positions enter at bid and exit/trigger on ask.
- A gap through a stop at the next available candle open exits at that open (adverse gap); a gap through a target exits at the target (no favorable gap improvement).
- If stop and target are both touched in the same candle and their order is unknowable, assume stop first and flag `ambiguous_intrabar`.
- Preserve the exit trigger candle and reason, including stop, target, stop-gap, or target-gap.

OHLC cannot reveal the exact intrabar trigger time. Store both the trigger candle open and its close. For a completed trade, report a duration interval bounded by entry time to exit-candle open and entry time to exit-candle close. Use entry-to-exit-candle-close as the primary, consistent bar-resolution duration for summary statistics, and label it as a bar-close convention, not an observed tick-exact holding duration. Keep the interval endpoints so users can see the timing uncertainty.

### 3.5 Costs

Keep duration measurement independent from cost approval:

- **Spread:** needed for executable-side prices and therefore may affect whether/when stop or target is touched. Use the prespecified historical spread input or explicitly labelled sensitivity scenarios. Do not treat unknown spread as zero for the primary duration estimate.
- **Commission:** report separately as an experiment cost assumption. It does not determine the price trigger time under this study.
- **Slippage:** use only an explicit scenario assumption for exit price impact. It does not change the historical trigger time; do not claim observed slippage without execution observations.
- **Swap:** apply rollover counts only in a separately labelled cost calculation using entry/exit timing and explicit rates/assumptions. Cost estimation neither creates a time exit nor changes the observed replay exit.

No replay statistic becomes production evidence by virtue of being calculated. A replay-derived holding distribution can inform a later holding-assumption proposal, which still requires independent cost-policy review and approval. It is not itself a maximum holding guarantee.

## 4. Data gaps, censoring, and bias controls

### 4.1 Expected closures

Carry an open position over weekends and documented market closures; no candles are expected during those intervals. Holding duration is elapsed UTC wall-clock time, so closed-market time remains part of elapsed duration. At the first reopening bar, apply the gap/open execution rules to the first available price. Report closure time separately where practical.

### 4.2 Unexplained gaps while open

If an unexplained data gap occurs while a position is open, the missing interval could contain a stop/target event. Do not assume the position survived. Censor the observation at the last reliable point before the gap and classify it `unresolved_data_gap`; exclude it from completed-duration statistics. Retain it in the unresolved count and report the censor time and gap. A protocol may define a different treatment only with pre-replay evidence and approval.

### 4.3 Period/data end

At the end of an evaluation period or usable dataset, any still-open position is `unresolved` and right-censored. Keep its entry time, last reliable observation time, candles observed, strategy/instrument identity, and censor reason. Do not count it as zero, a completed trade, a stop, or a target. Exclude it from completed-trade mean/quantiles; report unresolved counts and censoring separately. Do not extend a period using later-period prices.

### 4.4 Look-ahead and leakage controls

- Decisions use only complete candles at or before the decision time.
- Entries use only the next candle open; the decision candle's close is not an executable entry.
- Stops/targets and strategy context are generated using information available at the decision time; no future swing confirmation, target, spread, or regime label may influence them.
- Enforce strict warm-up, start/end boundaries, and no post-period price reads. Keep out-of-sample data untouched until the approved run stage.
- Preserve prefix-invariance tests: evaluating a prefix must produce the same strategy outputs through that prefix as evaluating the full history.
- Freeze strategy versions, parameters, data hashes, replay code fingerprint, spread/cost assumptions, and period boundaries before each registered run.

## 5. Statistical reporting

Produce one row/report per strategy × instrument × evaluation period. Report the development/mechanics and out-of-sample results separately; never combine them without a separately specified analysis.

### 5.1 Required counts and duration summaries

For every cell report:

- valid completed trades;
- unresolved/open trades, separated by `period_end`, `data_end`, and `unresolved_data_gap`;
- qualified candidates, construction failures, unfilled entries, and signals skipped while a cell position was open;
- mean and median primary holding duration;
- 75th, 90th, and 95th percentile primary holding duration;
- minimum and maximum completed duration;
- the same duration unit in hours and M15 candle counts, with primary duration convention stated;
- stop, target, stop-gap, target-gap, and ambiguous intrabar exit counts and proportions;
- trade-level duration bounds for exit-candle uncertainty;
- data coverage, exclusions, gaps, and cost/spread scenario labels.

Use a documented quantile estimator and a fixed duration precision method. Provide uncertainty intervals (for example, trade-level bootstrap intervals with method and seed fixed before the run) for mean/median and upper quantiles where sample size permits. Quantile confidence intervals must respect independent trade observations as far as the design allows; repeated candidates/episodes and overlapping positions can reduce effective sample size.

### 5.2 Insufficient observations

There is no approved M15 minimum completed-trade count for duration estimation. Do not borrow the H1 protocol's ≥30 threshold: it is a reporting rule for R statistics, not a duration-quantile guarantee. Before replay, select a minimum precision target for median and tail-quantile intervals, and determine the needed sample using a documented method or simulation under plausible distributions. The target may differ by statistic.

If a cell misses the prespecified count or precision target, report observed counts and descriptive summaries only when mathematically defined, label inferential estimates `INSUFFICIENT_SAMPLE`, suppress unsupported confidence claims, and make no strategy-wide holding claim. Do not pool cells to pass a threshold.

## 6. Proposed replay architecture

### 6.1 Reuse

Subject to focused verification during implementation, reuse:

- `replay.dataset` validation, UTC parsing, fingerprints, and candle-gap reporting, extended for M15;
- `replay.periods` strict decision-time boundaries and censoring model, extended for M15;
- the existing causal snapshot builder and strategy context/interface for closed-candle evaluation;
- the four-strategy result contract and strategy IDs/versions;
- strategy-specific Phase 4 construction and `RiskPolicy` rules where callable offline;
- `replay.simulation` entry/stop/target/gap/intrabar semantics, extended to explicit duration bounds, gap censoring, and per-strategy identity;
- replay fingerprints and registration safeguards, extended to cover all new strategy/coordinator/assessment modules that can affect results;
- JSON-safe reports and deterministic experiment configuration.

The current `replay.runner` evaluates T6 only. `replay.config` rejects M15 and non-TC strategy IDs. `replay.assessment` is TC-specific. The dataset/period code supports H1/H4/D1 only. The current metrics provide mean holding duration but not median or quantiles. Each of these areas requires extension for this scope.

### 6.2 Independent runner design

Use a runner that evaluates all four strategy records at each valid decision time, then branches each strategy independently into its own assessment and simulation stream. Keep strategy evaluation failures isolated and explicit. Do not run coordinator selection in this first study. Each event/trade record must carry:

- broker symbol, internal symbol, timeframe;
- strategy ID, version, parameter fingerprint;
- decision/candidate ID and setup/episode reference;
- dataset, configuration, implementation, and period fingerprints;
- entry, exit trigger candle, duration interval, exit reason, and censor status.

### 6.3 Result storage and separation

Write immutable research outputs (per-trade records, aggregate summaries, dataset validation reports, and run manifest) under a dedicated, non-production research-results directory outside `data/`, the production journal, and the cost-policy registry. Use a unique run directory keyed by registered experiment identity and content fingerprints; refuse collisions rather than overwrite. Store no account identifiers, balances, or broker position identifiers because the replay is hypothetical.

Registration metadata may use the approved research/replay registry once its location and permissions are approved. Registration is not a decision journal event, production `COST_TERMS`, or cost approval. Do not add replay output to the production decision journal or migration schema.

## 7. Acceptance criteria

An implementation is ready for independent review only when:

1. M15 exact-boundary validation, UTC alignment, strict period boundaries, and 661-candle warm-up are tested.
2. Each of the four strategy IDs produces independent, contract-valid records on synthetic M15 fixtures; unknown versions/strategies fail clearly.
3. Per-strategy assessment uses the frozen live-equivalent construction rules, with cross-check tests against the Risk Engine for all applicable strategy paths.
4. Test fixtures cover next-bar entry, both directions, stop, target, gap-through-stop, gap-through-target, same-bar stop/target ambiguity, unfilled entry, expected weekend closure, unexplained gap censoring, and period/data-end censoring.
5. Trade records preserve entry time, exit trigger bar, exit-time interval, primary duration, candles held, exit reason/censor reason, strategy, instrument, and configuration/data fingerprints.
6. Repeated-signal/episode rules and independent overlap semantics are deterministic and tested.
7. Costs are labelled assumptions, missing spread cannot silently become zero in the primary run, and duration estimates remain distinct from cost feasibility and production cost evidence.
8. Summary quantiles, confidence intervals, insufficient-sample status, and censor counts are tested on known synthetic fixtures; no missing/censored durations are converted to zero.
9. Prefix-invariance, determinism, data-boundary, and out-of-sample registration protections cover the extended implementation.
10. Outputs remain in the research artifact location, are collision-safe, and cannot write to production journals, registries, or `COST_TERMS`.
11. Focused and required regression gates pass on supported Python versions; Ruff/lint and independent code/data-protocol review pass before real-data replay approval.

Passing tests or an implementation review do not approve a replay run or cost assumption.

## 8. D11/D12 and approval register

| Approval/decision | Existing scope/status | Requirement for this M15 study |
|---|---|---|
| **Tracker D11** | Existing register defines a sequence for EURUSDc H1: canonical registry directory, development registration, development replay, out-of-sample registration, and one OOS run. None is approved in the inspected register. | It is not blanket M15 authority. Each M15 experiment needs explicit registration/run authorization under the approved registry safeguards. User must decide whether to extend D11 or issue a separate M15 registration approval. H1 D11 stages can proceed independently but are neither a prerequisite substitute nor authorization for these 12 cells. |
| **Tracker D12** | Formal acceptance of `JOHANNA_BASELINE_EVALUATION_PROTOCOL.md` for its existing baseline scope is pending. | M15 needs a separately accepted duration protocol with M15 periods, trade definition, censoring, sample precision, and analysis rules. Accepting D12 as written does not automatically accept this document. User must decide whether D12 is extended or whether this M15 specification receives its own protocol approval. |
| **D-EV-2 / Tracker DATA** | Data scope and exports remain pending. | Must approve exact symbol/timeframe scope and the source/export process before M15 data is supplied or acquired for this research. |
| **D-EV-3** | M15 periods and formal H1/H4/D1 periods are pending. | Must set/accept M15 coverage, period split, data freeze, and warm-up boundaries before registration. |
| **D-EV-5** | Episode identity rules remain unresolved. | Must freeze repeated-signal/episode handling before confirmatory replay. |
| **D-EV-11 / D-EV-17 / D-EV-19** | Replay extension, implementation fingerprint coverage, and spread accounting decisions remain pending in the empirical-validation register. | Required for a confirmatory four-strategy M15 run; scope the approvals to include M15 and all strategy-specific replay components. |
| **D15 / D16** | Cost evidence collection/integration are separate tracker workstreams; production `COST_TERMS` must remain unchanged absent their approvals. | Not required to calculate gross holding durations, but a cost-aware duration scenario needs explicit assumptions. Replay observations never self-approve cost assumptions. |

### 8.1 Dependency interpretation

The existing H1 D11 sequence and D12 protocol decision may proceed independently for their stated scope. Neither has to be treated as a prerequisite for this research specification document. Before **M15 replay**, however, the M15 data scope, accepted M15 protocol/periods, replay implementation and independent review, and explicit experiment registration/run approval must all be complete. Whether the existing Tracker D11/D12 identifiers are formally extended or separate approvals are recorded is an unresolved governance decision; no H1 approval should be inferred to cover M15.

## 9. Recommended implementation sequence

1. Review and decide this specification, especially study periods, spread treatment, episode identity, sample precision, and the D11/D12 approval route.
2. Approve M15 data scope and supply/export exact-symbol history outside production data roots. Inspect provenance and history depth; convert only after a separately approved converter design supports M15.
3. Freeze dataset quality rules, exclusions, data hashes, development/OOS windows, strategy versions/parameters, and the statistical analysis plan.
4. Implement M15 dataset/period support and independent four-strategy replay with strategy-specific Phase 4 construction, lifecycle records, gap censoring, and summary statistics. Keep outputs in isolated research artifacts.
5. Run focused synthetic tests, required regression gates, and independent implementation review. Register the exact data/config/code identity under the approved research process.
6. Obtain explicit authorization for development/mechanics replay. Review data and mechanics without tuning rules.
7. Only after separate approval, run the registered untouched evaluation period once and report each cell independently with uncertainty and limitations.
8. If results support a later M15 swap assumption, prepare that as a separate proposed cost-policy record and route it through D15/D16 evidence and approval. Do not auto-promote a replay statistic.

## 10. Unresolved research decisions

Before the protocol can be frozen, decide:

- M15 period split, data freeze date, and whether H1 protocol dates are suitable calendar anchors;
- source/export provenance and acceptable M15 history quality/coverage thresholds;
- historical spread source and primary spread treatment (bid/ask data versus explicitly labelled scenarios);
- candidate-to-position construction equivalence for BR1/RR3/LS1 and any strategy-specific target/stop edge cases;
- repeated candidate and episode identity rules, plus whether independent streams permit cross-strategy overlap (proposed yes, as separate estimands);
- gap censoring and expected closure calendar details;
- quantile estimator, confidence interval method, and precision-based sample-size criteria;
- whether D11 and D12 are extended or separate M15 approval records are required;
- what level of independent review and regression evidence is required before real-data execution.

Until those decisions and approvals are recorded, all twelve experiment cells remain **NOT READY**. No holding-period value is estimated or proposed here.

## 11. Architecture references inspected

- `src/johanna/replay/dataset.py`, `config.py`, `periods.py`, `runner.py`, `assessment.py`, `simulation.py`, `metrics.py`;
- `src/johanna/analysis/strategy_interface.py`, `strategy_contract.py`, and the strategy modules;
- `src/johanna/risk_engine.py` and `src/johanna/cost_evidence.py`;
- `docs/JOHANNA_EMPIRICAL_VALIDATION_READINESS.md`, `docs/JOHANNA_EMPIRICAL_VALIDATION_REGISTER.md`, `docs/JOHANNA_OUTSTANDING_WORK_REGISTER.md`, `docs/JOHANNA_BASELINE_EVALUATION_PROTOCOL.md`, and `docs/JOHANNA_M15_IMPLEMENTATION.md`;
- research data inventory under `C:\Users\thato\JohannaResearch\history\converted` (file inventory only).

