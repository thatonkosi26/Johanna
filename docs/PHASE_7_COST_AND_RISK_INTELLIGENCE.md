# Phase 7: cost and risk intelligence: architecture, methodology, API and frontend

**Status:** implemented on 5 December 2026, on the working tree of branch `phase-2.1-live-market-analysis`.

**Scope:** research and decision support only.
- Execution remains **DISABLED**.
- `COST_TERMS` remains **empty** and no production cost record is approved, so every live proposal stays UNVERIFIED on costs.
- **D16 (5 December 2026): implemented and tested.** The Risk Engine's only cost source is now the user-approved cost-policy registry, read through `ProductionCostGate`. The `costs/` package feeds it only through the `costs.admission` bridge and your approval. See §9.
- **D15: partial.** Real Exness Standard Cent platform evidence was collected read-only (USC confirmed by tick values; account type indicated, not conclusive). Commission and slippage are not verified. See §9 and [D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md](D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md).
- The production journal stays at schema v6.

Companion documents:
- [PHASE_7_ACCEPTANCE_MATRIX.md](PHASE_7_ACCEPTANCE_MATRIX.md)
- [PHASE_7_IMPLEMENTATION_REPORT.md](PHASE_7_IMPLEMENTATION_REPORT.md)

---

## 1. Architecture

```
MT5 (read-only) ──► LiveMarketService ──► AccountIntelligenceService
                         │  bars(H1) / exposure_read / risk_calculations
                         ▼
                   RiskService (per proposal)
                    ├─ CorrelationService ── correlation.estimate (pure)   [new]
                    └─ risk_engine.plan_trade ─► MT5 calculators ─► finalise   (stage 1, 2)
                                                         │
DecisionCycleService (on request only)                   ▼
  members ─► RE assessment per member ─► risk_allocation.allocate (stage 3) [new]
         ─► opportunities.build_opportunity_set ─► calendar ─► final_decision.resolve
```

| Module | Role in Phase 7 |
|---|---|
| `risk_engine.py` (v8) | Pure (no I/O, no clock). Adds the mandatory `exposure` area, `CATEGORIES`, cost reason codes, the partial-cost bound, `cost_impact`, bounds mode (no masking) and `apply_allocation` (lower-only) |
| `correlation.py` (new) | Pure estimator, plus a small read-only service that reads H1 bars through the existing `live_market.bars` |
| `risk_allocation.py` (new) | Checks the approved M15 proposals of one cycle together. Pure apart from an optional read-only `correlate` callable |
| `risk_service.py` | Fetches correlation estimates for the instruments of open positions and orders only. With no exposure, it makes no reads |
| `decision_cycle.py` | Runs allocation before classification. `oset["allocation"]` carries the summary |
| `opportunities.py` | `pair_legs` and `ISO_CURRENCIES` now come from `risk_engine` (single source). `ENFORCED_LIMITS` replaces "saved, not enforced". The RE view gains categories, blocked checks, risk amount, margin, cost codes and allocation |
| `trading_config.py` | Reports the enforced limits. Saved preferences are compared with them (MATCHES or CONFLICT) and never applied |
| `cost_evidence.py` | `TIMEFRAMES` now includes **M15**. No M15 holding value is proposed or approved |
| `web/modules/cost_risk.js` (new) | Presentation of the new fields. No calculation |

**Status rule (unchanged):**
- any rejection gives **REJECTED**;
- otherwise, any unverified item gives **UNVERIFIED**;
- **APPROVED_FOR_MANUAL_REVIEW** requires every mandatory area to pass:
  - data;
  - construction;
  - per-trade risk;
  - daily risk;
  - broker;
  - margin;
  - costs;
  - **exposure**.

## 2. Structured categories

Every check, rejection and unverified item carries a `category`:

| Category | Meaning |
|---|---|
| `INPUT_UNAVAILABLE` | Market, account, analysis or exposure data missing, stale or not tied to the account |
| `AUTHORISATION` | Coordinator authorisation, strategy candidate, market ambiguity |
| `CONSTRUCTION` | Entry, stop-loss, take-profit, gross reward:risk |
| `BROKER_SPECIFICATION` | Instrument specification, trade or execution mode, stops level |
| `CALCULATION_INCOMPLETE` | Conversion or calculator methods disagree or are unavailable |
| `COST_EVIDENCE` | A required cost is not established (missing, expired, out of scope, unconvertible) |
| `COST_LIMIT` | Established costs push net reward:risk below the minimum |
| `BLOCKED_BY_COSTS` | A **dependent** check that needs the cost-inclusive volume (`blocked_by: "costs"`); also listed in `blocked_checks` |
| `RISK_LIMIT` | Per-trade or daily risk limit |
| `MARGIN` | Free margin or margin level |
| `EXPOSURE` | Open-position count or directional currency risk |
| `CORRELATION` | Correlated-risk limit, or missing correlation evidence |
| `ALLOCATION` | Simultaneous-allocation verdict |

`categories` on the result lists the distinct categories behind `rejection_reasons` and `unverified`. A consumer can therefore tell, without reading free text:
- a verified rule breach;
- missing evidence;
- a check that is merely blocked by missing costs.

## 3. Cost intelligence

### 3.1 Components and provenance

These follow the unchanged F1 rules in `cost_evidence`:

| Component | Source | Treatment |
|---|---|---|
| Spread | Live quote | Already inside the entry and exit price distances; **never added again** |
| Commission | `CostTerms` evidence, VERIFIED and current (30 days), covering the instrument, with a matching broker-terms fingerprint and lot size | Converted to USC per lot round trip |
| Swap | Live MT5 rate and broker rollover schedule; an **approved holding assumption** for the timeframe is needed when the swap is a cost | Credits are never counted in favour |
| Slippage | `CostTerms` evidence (bound in points per side) | Applied adversely to entry and exit |

Each component view keeps its evidence record:
- source reference;
- evidence date;
- approval and expiry dates;
- status;
- broker-terms fingerprint.

Phase 7 adds `reason_code` and `cause` to each component.

**Reason codes:**
- `COST_COMMISSION_<status>` and `COST_SLIPPAGE_<status>`, where status is `MISSING`, `EXPIRED`, `OUT_OF_SCOPE`, `BROKER_TERMS_CHANGED`, `LOT_SIZE_MISMATCH`, `UNCONVERTIBLE`, …;
- `COST_SWAP_RATE_UNVERIFIED`, `COST_SWAP_MODE_UNCONVERTIBLE` and `COST_SWAP_TRIPLE_DAY_UNVERIFIED`: cause `broker_data` (U2);
- `COST_SWAP_HOLDING_NOT_APPROVED`: cause `cost_evidence` (U3);
- `COST_SWAP_ENTRY_VALIDITY_UNKNOWN` and `COST_SWAP_SCHEDULE_UNKNOWN`: cause `calculation`.

### 3.2 Net reward:risk and cost impact

- **All costs established:**
  - net = (price reward − cost) / (price risk + cost);
  - it must be at least 2 (unchanged);
  - a breach is a rejection with category `COST_LIMIT`.
- **Some costs missing (Phase 7 partial-cost bound):**
  - every cost is ≥ 0, so the sum of the established components is a lower bound `lb`;
  - if (reward − lb) / (risk + lb) < 2, the breach is **certain**, because the missing costs can only lower the ratio;
  - this is a **rejection** (`net_reward_risk_bound`, `COST_LIMIT`);
  - otherwise the net gate stays UNVERIFIED (`COST_EVIDENCE`);
  - a missing component is never zero; it simply cannot raise the bound.
- **`cost_impact` reports:**
  - gross ratio;
  - net ratio, or its upper bound;
  - cost per lot, or its lower bound;
  - cost share of risk and reward reduction (labelled lower bounds when costs are incomplete);
  - per-component status, value, code and cause.
- **Zero-cost operation:** supported explicitly. Verified zero commission, a zero slippage bound and a zero or credit swap give cost 0, so the net ratio equals the price-based ratio and the reason-code list is empty.

### 3.3 M15 holding timeframe

**Before Phase 7:**
- `cost_evidence.TIMEFRAMES` was H1, H4 and D1;
- a negative swap on an M15 proposal could never be established, even though M15 is the **only** decision-eligible timeframe.

**Phase 7 change:**
- M15 is now a supported holding timeframe;
- **no M15 value is proposed** (`HOLDING_PROPOSALS` is unchanged) and none is invented in production or fixtures;
- an M15 value needs the same explicit approval as any other;
- `/api/costs/readiness` now lists M15, so readiness correctly reports a missing M15 holding as blocking wherever the swap is a cost.

**Limitation:** the cost-policy registry table in the journal (v5, unchanged in v6) still restricts records to H1, H4 and D1. Since D16 that registry **is** the Risk Engine's cost source, so an M15 holding value cannot reach the engine until the table is migrated. That migration needs your M15 value and separate authorisation; it was not made.

## 4. Risk intelligence

### 4.1 Per-trade, daily, sizing and volume

These are unchanged:
- 0.5% of equity per trade;
- 2% of min(balance, equity) per broker trading day, including realised losses and open and pending risk;
- volume rounded down to the broker step and never raised to the minimum;
- the MT5 calculator is reconciled with the tick-value and contract-size methods.

Phase 7 changes the sizing budget:

> budget = min(per-trade limit, remaining daily allowance, currency headroom, correlated-group headroom)

The volume is therefore chosen inside every limit. `risk_budget_basis` names the binding limit. A headroom too small for the broker minimum is a rejection whose category names the limit (`EXPOSURE` or `CORRELATION`).

### 4.2 Margin, free margin and margin level

**Verified volume:** unchanged. The MT5 margin calculator is reconciled with the formula, then two checks follow:
- free margin after the trade must stay above 0;
- margin level after the trade must stay above the margin call (in percent mode).

The margin view now also reports the account baseline:
- margin used before;
- equity;
- margin-call level.

### 4.3 No masking: bounds mode (fixes defect §21, scenario S12)

**Before:** with costs missing, `plan_trade` returned before every calculator request. The MT5 profit calculator, margin reconciliation, free margin and margin level were never evaluated, so a free-margin failure was hidden behind a cost-only UNVERIFIED.

**Phase 7.** The broker checks always run, right after construction. When costs are not established, the calculators run at the **volume bounds**:

| Request | Volume | Meaning |
|---|---|---|
| Profit at SL and TP | Broker minimum | Reconciliation with the tick-value method. A disagreement is an **independent** UNVERIFIED (`CALCULATION_INCOMPLETE`) |
| Margin | Broker minimum | A free-margin or margin-level failure here holds at **every** volume, so it is a **REJECTED** (`MARGIN`) |
| Margin | Price-risk-only maximum (an upper bound: costs only lower the volume) | A pass here holds at every volume, so it is `passed`. Otherwise the result depends on the cost-inclusive volume: UNVERIFIED `BLOCKED_BY_COSTS` |

- The final-budget and final daily checks need the cost-inclusive loss. They are recorded as `BLOCKED_BY_COSTS`.
- No volume is ever proposed without established costs.

### 4.4 Structural currency exposure

**Phase 7 parameters.** None was defined before; these are derived and fixed, and not settable from any API.

| Parameter | Value | Derivation |
|---|---|---|
| `max_open_positions` | **4** | Open positions + pending orders + the proposal. Equals 2% daily ÷ 0.5% per trade: the number of full-size trades the daily limit can hold |
| `max_currency_risk` | **1.5%** of min(balance, equity) | 3 × the per-trade limit. One currency direction can hold at most three full-size trades and never the whole daily budget |

**Method:**
- Each open position or pending order adds its verified risk to stop-loss to the currency it is long and to the currency it is short.
- The proposal's two legs, for example a buy on EURUSD (long EUR, short USD), are checked against those sums.
- Opposite directions are **not netted** (conservative).
- An item whose legs cannot be classified, such as a non-ISO symbol, counts against **both** proposal legs.
- Exhausted headroom is a rejection (`EXPOSURE`). Otherwise the headroom caps the sizing budget.

### 4.5 Statistical correlation

**Phase 7 method** (`correlation.py`, version 1):
- **Observations:** H1 bars from the existing read-only bar path. Only *complete* and *valid* bars that closed at or before the evaluation are used: no forming bar, no look-ahead.
- **Alignment:** identical bar open times. Each return spans two consecutive *common* timestamps, so a gap in either series never pairs returns over different intervals.
- **Statistic:** Pearson correlation of log close-to-close returns over the latest **500** common bars, about three weeks.
- **Sufficiency:**
  - at least **250** paired returns;
  - the newest common bar closed within **3 h**;
  - finite positive closes;
  - non-zero variance.
  Anything else is **insufficient**, reported with its reason and never treated as zero.
- **Uncertainty:** a 95% Fisher-z interval, which always contains the estimate.
- **Direction:** for opposite sides the sign flips, so a long and a short in positively correlated instruments offset. The conservative (upper) end of the adjusted interval is used.

**Correlated group** of the proposal:
- an item belongs to it when it is the same instrument on the same side (identity), or when its adjusted upper bound is ≥ **0.70** (`correlation_threshold`);
- the group's risk plus the proposal must stay within **1.5%** (`max_correlated_risk`, 3 × per trade).

**Unknown correlation** (no estimate, failed read, unsupported instrument):
- if the known group already exhausts the limit, the result is a **rejection**: the certain breach is not hidden;
- otherwise it is **UNVERIFIED** (`CORRELATION`, `correlation_evidence`): never uncorrelated.

**Reads:** estimates are fetched only for instruments with open exposure, and cached for 60 s. Correlation never reads, writes or changes anything else.

## 5. Simultaneous allocation (Risk Engine stage 3)

`risk_allocation.allocate` runs inside the explicit, on-request decision cycle. **Candidates** are complete M15 members whose RE result is `APPROVED_FOR_MANUAL_REVIEW` and internally consistent. Research timeframes are never allocated.

1. **One account state.** Every candidate must name the verified account server and have read the same number of open positions and orders as the cycle's single exposure sample. Otherwise every candidate is UNVERIFIED (`INPUT_UNAVAILABLE`).
2. **Untrusted exposure.** The status is `not_evaluated` and **nothing is changed**: the resolver's existing temporary WAIT is preserved.
3. **Order.** Proposals are ordered by the existing ranking key: exposure tier, then net reward:risk descending, then gross descending, then fewer cautions. Equal keys form one group, decided **all-or-none**. There is no symbol, identity or input-order tie-break.
4. **Combined check per group.** Each group is added to the accepted set only if the combined set meets every limit:
   - open positions;
   - daily (used + Σ risk ≤ limit);
   - directional currency;
   - correlated group (pairwise proposal correlation; unknown is never zero);
   - free margin;
   - margin level (Σ margin).
   A certain breach rejects the whole group (`ALLOCATION`). A breach that depends only on unknown correlation leaves it UNVERIFIED (`CORRELATION`).
5. **Applying verdicts.** `risk_engine.apply_allocation` applies each verdict. It is **lower-only**: it can reject or leave unverified, never approve.

Consequences:
- The rule is a pure function of its inputs, so it is **deterministic and idempotent**.
- It is **permutation-invariant**: the test suite checks all 24 orders.
- A replayed identical cycle keeps its outcome id and is only "observed again" in the v7 journal.

## 6. API

| Endpoint | Phase 7 additions |
|---|---|
| `GET /api/risk/proposal` | `risk_engine_version` = 8; `validations.exposure`; `exposure` (limits, currency rows, correlated group with members, evidence and membership); `cost_impact`; `costs.reason_codes`; per-component `reason_code`/`cause`; `costs.per_lot_lower_bound`; `blocked_checks`; `categories`; a `category` on every check and reason; `margin` in bounds mode (`mode`, `at_minimum_volume`, `at_maximum_volume`); `allocation` (null for a single proposal) |
| `POST/GET /api/decision/cycle` | `opportunity_set.allocation` (status, reason, rule, groups, limits, totals); `exposure.enforced_limits`; per-opportunity `re` view with `categories`, `blocked_checks`, `risk_amount`, `margin_required`, `cost_reason_codes` and `allocation` |
| `GET /api/costs/readiness` | `holding` now includes M15. D16: `cost_gate`, the production gate view (source, status, evidence class, approved components with source, approval and expiry, holding periods, and excluded records with a code) |
| `GET /api/risk/proposal` (D16) | `costs.terms.source`: the same gate view, as used for this evaluation |
| `GET /api/configuration` | `active_policy` reports `max_open_positions`, `currency_exposure_limit_pct`, `correlated_risk_limit_pct` and `correlation_limit`. The saved `max_open_positions`, `currency_exposure_limit_pct` and `correlation_limit` are compared with them (MATCHES or CONFLICT) |

- No endpoint was added.
- No endpoint accepts a policy or cost value.
- Nothing is written except the existing journals.

## 7. Frontend

**Current Candidate (risk) page.** Everything here is presentation of backend fields only. Three things are unchanged:
- there is no new control;
- the strategy selector remains the only control;
- no figure is recalculated in the browser.

New and changed elements:
- **Category summary:** "Rejected by …" and "Unverified because of …" chips. They are neutral in colour; "Blocked by costs" is amber and dashed.
- **Reason lists:** each item carries its category chip. A dependent check is labelled "(dependent check: not evaluable until costs are established)".
- **Checks blocked by missing costs** panel (amber).
- **Exposure & correlation** panel:
  - open-position count against the maximum;
  - per-currency existing risk, limit and headroom;
  - the correlated group (known, unknown, limit, headroom);
  - a member table with evidence and membership; UNKNOWN is shown as such.
- **Cost intelligence** panel:
  - gross ratio, and net ratio or its upper bound;
  - cost per lot or its lower bound;
  - share of risk;
  - per-component status, value, code and cause;
  - evidence provenance (source, evidence, approval and expiry dates).
  It also states that synthetic or missing evidence is never shown as broker evidence.
- **Margin:** in bounds mode, both volume bounds are shown. Otherwise the requirement, free margin before and after, and margin level against the margin call.
- **Daily risk:** utilisation (used / limit) and this proposal's cost-inclusive risk.
- **Validations:** now include "Exposure & correlation".
- **Cost evidence readiness** panel:
  - loading, error and stale states;
  - labelled DIAGNOSTIC ONLY · APPROVES NOTHING;
  - holding columns for M15 (decision) and H1/H4/D1 (research);
  - "evidence complete (not an approval)" is never green.

**Decision cycle panel:**
- Other M15 pairs can be added as members (checkboxes).
- The backend refuses more than four members, and the refusal is shown.
- A new **Simultaneous allocation** section lists the status, groups, outcomes, reasons and totals verbatim.
- "Saved limits: saved, not enforced" is replaced by the **enforced exposure limits**.
- The DECISION ELIGIBLE and RESEARCH ONLY chips are unchanged.

## 8. Limitations (not concealed)

1. **No approved real cost evidence (D15 partial).**
   - `COST_TERMS` is empty, so every production proposal stays UNVERIFIED on costs. Phase 7 makes that state more informative; it does not resolve it.
   - Synthetic terms exist in tests only and are labelled as such.
2. **D16 integrated; no production approvals yet.** The pathway is tested with labelled synthetic fixtures only. No real evidence has been recorded or approved in the production registry. Live approval readiness is **not** claimed.
3. **No M15 holding value.** M15 is supported, but no value is proposed or approved. An M15 negative swap therefore stays UNVERIFIED until a value is approved.
4. **Journal holding registry (v5 table, unchanged in v6).** It still accepts only H1, H4 and D1 records, so an M15 holding cannot be stored. No production migration was made.
5. **Correlation evidence availability:**
   - correlation needs H1 history from the live bar path;
   - CACHED, archived or unavailable bars give "unavailable";
   - around the weekly market open, or with fewer than 250 common bars, open exposure makes the correlated limit UNVERIFIED.
   This is fail-closed by design.
6. **Unsupported exposure instruments.** Instruments outside the supported pairs (for example metals) have no correlation estimate, so the correlated limit is UNVERIFIED while such a position is open. Their currency legs count against both proposal legs.
7. **Parameter status.** The exposure parameters (4, 1.5%, 1.5%, 0.70, H1/500/250/3 h) are Phase 7 derivations, not externally validated. They are fixed in `RiskPolicy` and `CorrelationParameters`, and a change needs separate approval.
8. **Allocation scope:**
   - allocation applies only inside an explicit decision cycle;
   - single `GET /api/risk/proposal` calls are assessed alone, against the live exposure;
   - the cycle's baseline is the most conservative of the candidates' own reads.
9. **Holidays.** Holiday rollover adjustments remain unmodelled (unchanged).

## 9. D15/D16: production cost-gate reconciliation and real evidence (5 December 2026)

Full detail, including the real capture and the review of the Codex collector, is in [D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md](D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md).

### 9.1 D16: one authoritative pathway

`research evidence → costs.admission.admit() → CostComponent (PROVISIONAL) → CostPolicyRegistry (journal, append-only) → your APPROVED decision → ProductionCostGate.snapshot() → RiskInputs.costs → Risk Engine`

| Module | Change |
|---|---|
| `cost_gate.py` (new) | `ProductionCostGate`: current user-approved registry records only, fail-closed. Gives no terms when the journal is unavailable or the registry is not installed or unreadable. Excludes synthetic-labelled records by default, and excludes conflicting approvals (both records, named). `static_view` describes static terms. |
| `costs/admission.py` (new) | `admit()`: a `costs/` record becomes a PROVISIONAL `CostComponent` (never VERIFIED), or a coded refusal. `records_from_capture()`: a collector capture becomes `InstrumentSpec` and `SpreadSample` research records. |
| `cost_policy.py` | `approved_records()` (approved records without set validation, so the gate can resolve conflicts per record). `proposed_terms()` now builds on it; behaviour unchanged. |
| `risk_engine.py` | `RiskInputs.cost_source`, reported verbatim as `costs.terms.source`. The decision logic is unchanged and the version stays 8. |
| `risk_service.py` | `costs` accepts `CostTerms` or a `ProductionCostGate`. One snapshot is taken per evaluation. `cost_snapshot()` added. |
| `application.py` | `RiskService(costs=ProductionCostGate(cost_registry))`. Cost readiness reports `cost_gate`. |
| `operations.py`, `strategy_coordination.py` | Readiness reports the gate's terms. The coordination note no longer reads the empty constant. |
| `web/modules/cost_risk.js` | "Cost evidence source" row; production-gate block in the readiness panel; configuration line (Exness Standard Cent, USC). |

**Invariants:**
- one source of truth, with no parallel gate;
- the Risk Engine's own checks still decide (status, scope, broker-terms fingerprint, lot size, effective date, 30-day expiry, conversions);
- nothing is approved automatically;
- spread and swap are never recorded (no double counting);
- missing is never zero;
- margin, risk, exposure and allocation failures stay visible and still REJECT;
- allocation is lower-only;
- synthetic evidence is labelled in every view and excluded from production by default;
- production modules still never import `costs/`.

### 9.2 D15: evidence status

| Evidence | Status |
|---|---|
| Broker, account currency (USC), leverage | Collected (MT5, 5 December 2026) |
| Account type Standard Cent | **Indicated, not conclusive.** MT5 has no account-type field. |
| Contract size, digits, point, tick size and value, pip, volume limits, margin and profit currency, swap mode, rates and triple day | Collected for EURUSDc, GBPUSDc and USDJPYc (and 23 other forex symbols), validated by the production parser |
| Spread | Observed, but **stale** (Friday close). Not a typical-cost claim. A market-hours sample is needed. |
| Illustrative margin | Collected (USC; hand-checked) |
| Commission (Standard Cent) | **UNVERIFIED.** The official page refuses automated retrieval (HTTP 403). No Standard-account value was borrowed. |
| Slippage | **UNVERIFIED.** No trades, no history. |
| M15 holding value | **Unresolved.** Needs your value and a registry migration (§3; collector document §7). |

### 9.3 Tests

- `tests/test_d15_d16_cost_gate.py`: 83 tests. They cover admission, capture mapping, every gate failure mode, and the twelve approval-path cases for each of the four strategies, with the full registry path in temporary journals.
- `tests/test_mt5_cost_collector.py`: 25 tests.
- `tests/test_browser_p7.py`: 2 new browser tests.

All fixtures are synthetic and labelled. The full regression suite was **not** run, as instructed.
