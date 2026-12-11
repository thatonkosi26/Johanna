# Risk Engine: completion audit and independent-review package (initial)

Date: 2026-12-09.

Scope: Risk Engine v9 (`src/johanna/risk/risk_engine.py`, 3,099 lines), together with:
- its service and currency, cost-evidence, cost-gate, allocation and account-intelligence modules;
- the decision cycle's use of the engine;
- the plan and execution gateway checks.

Status: **audit prepared by Claude, not independently reviewed.** Claude has not approved its own work. This document does not grant or imply authorisation to trade.

## 0. Summary

| Dimension | State |
|---|---|
| Engineering | Mature, fail-closed design. Every mandatory area must pass; missing evidence gives `UNVERIFIED`, never a pass. Costs are never assumed to be zero. The new adversarial matrix (§7) found **no input degradation that produced a more permissive decision**. |
| Calculations | Implemented with dual-method cross-checks: tick value against contract size × conversion, and an MT5 profit calculator. Margin is checked against an MT5 calculator plus a hand formula. **Not yet independently verified.** |
| Broker and cost evidence | Instrument specifications have been read live once, read-only (D15/D16 collector, 2026-12-04). **Production `COST_TERMS` is empty. There is no approved commission, slippage or holding assumption.** As a result, every live proposal is currently `UNVERIFIED` (costs), by design. |
| Portfolio risk | Implemented (Phase 7): position count, directional currency risk, correlated risk, cycle allocation that can only lower results, and unknown exposure treated as unknown rather than zero. RD-10 instrument isolation is designed but not implemented. |
| Missing controls | **Maximum drawdown or overall loss limit:** not implemented. **Circuit breaker** (for example consecutive losses or equity peak drawdown): not implemented. **RD-5 per-user stricter preferences under administrator hard limits:** not implemented in the engine (preferences are compared, never applied). Each needs an owner decision on thresholds before implementation. |
| Independent review | Not done. No reviewer appointed (Gate E). |
| Operational readiness | Not ready: no approved costs, no D15 spread samples in market hours, no accepted holding policy, execution disabled. |
| Authorisation to trade | **None.** Execution is disabled by design (no `order_send`). |

## 1. Architecture and authority (as implemented)

```
Strategy suite (TC2, BR1, RR3, LS1) -> coordinator v2 (per instrument)
   |  authorises only CANDIDATE_FOR_PHASE4_REVIEW with a preferred strategy
   v
Risk Engine v9: plan_trade -> MT5 calculators (read-only) -> finalise
   |  areas: data, construction, per_trade_risk, daily_risk, broker, margin, costs, exposure
   |  APPROVED_FOR_MANUAL_REVIEW | REJECTED | UNVERIFIED
   v
Cycle allocation (Phase 7): one exposure sample + correlation; apply_allocation can only lower
   v
Opportunity set and ranking -> calendar -> final decision (R-Phase 5): retains or lowers
   v
Plans (Assisted / Autonomous mode): created only from a FRESH APPROVED result (control.py:716)
   v
Execution gateway: re-runs the Risk Engine; must be APPROVED again (control.py:122)
   v
DisabledExecutionService: refuses every submission (no order_send exists)

Side branches without authority:
- Gemini Trading Intelligence: shadow annotation only.
- ML: not built.
- Assistant: read-only.
```

**Authority checks against the brief (§6):**

| Brief item | Implemented? | Evidence |
|---|---|---|
| 1. Strategy identifies an opportunity | Yes | Strategy suite plus the coordinator. The engine recomputes the coordination itself and never trusts a supplied one (v7). |
| 2. ML evaluates candidate quality | Not built | Phase 6 is deferred. There is no code path. |
| 3. Gemini contextual assessment | Shadow only | `test_trading_intelligence_module_has_no_decision_authority`; annotations are stored separately. |
| 4. Portfolio intelligence | Yes | `allocate` and `apply_allocation`, which can only lower (`test_p7_allocation.py`). |
| 5. Risk Engine determines permission | Yes | Mandatory areas. A proposal is never approved while any mandatory item is unverified. |
| 6. Final resolution can only retain or reduce | Yes, by construction | `final_decision.resolve` maps to REVIEW_MANUAL, NO_TRADE or WAIT. Malformed input falls back to the safe default. |
| 7. Gateway checks explicit authorisation | Yes | A fresh RE re-run plus mode and emergency-stop permissions (`operating_modes.agent_permissions`). |
| 8. Broker execution only when separately authorised | Disabled | `verify_services` admits only a refusing execution boundary. Configuration cannot enable execution. |
| `APPROVED_FOR_MANUAL_REVIEW` is never an order | Yes | The note in every result. Plans need a separate approval, then the gateway re-checks. Execution refuses. |

## 2. Account and instrument verification (Exness Standard Cent)

Source: `docs/D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md` §4. This was a read-only capture on 2026-12-04 (Friday close). Classification:
- **VERIFIED (broker read):** read from MT5 and reconciled by the production parser.
- **PROVISIONAL:** a single observation, or not yet evidenced.

| Item | EURUSDc | GBPUSDc | USDJPYc | Status |
|---|---|---|---|---|
| Account currency USC (1/100 USD) | ✓ | ✓ | ✓ | VERIFIED. The cent unit is confirmed by tick values (tick size × contract × 100) |
| Contract size | 1,000 | 1,000 | 1,000 | VERIFIED |
| Digits / point / tick size | 5 / 0.00001 | 5 / 0.00001 | 3 / 0.001 | VERIFIED |
| Tick value (USC per tick per lot) | 1.0 | 1.0 | 0.6222 (converted at price) | VERIFIED. USDJPYc changes with price; the engine uses the larger of the entry and stop values |
| Volume min / step / max | 0.01 / 0.01 / 200 | same | same | VERIFIED |
| Leverage / margin | 1:2000; margin is returned in USC, and a hand check matched MT5 | | | VERIFIED. The engine still requires the MT5 calculator at each evaluation |
| Swap (points per lot per rollover) | −5.8 / 0.0 | −1.6 / −1.0 | 0.0 / −14.7 | VERIFIED at capture time. Rates change; the engine reads live rates per evaluation |
| Triple-swap day | Wednesday | Wednesday | Wednesday | VERIFIED |
| Spread | 6 pts | 31 pts | 18 pts | **PROVISIONAL.** Single stale Friday-close ticks; no spread record was created. A market-hours sample is needed |
| Commission | — | — | — | **NOT EVIDENCED.** No approved record |
| Slippage | — | — | — | **NOT EVIDENCED.** No approved record; never treated as zero |
| Account type "Standard Cent" | INDICATED_NOT_CONCLUSIVE | | | **PROVISIONAL** (the D14 owner confirmation is outstanding) |
| ZAR account | fails closed | | | RD-6 conversion hierarchy is decided but not implemented |

Advertised conditions and screenshots are not treated as evidence. The broker-terms fingerprint pins the account currency, unit and specification, so evidence recorded for a different account or specification is refused (`BROKER_TERMS_CHANGED`).

## 3. Costs and holding period

| Cost | Engine behaviour | Evidence state |
|---|---|---|
| Spread | Included once, through executable sides (entry at ask/bid, exits at trigger side) | Live per evaluation |
| Commission | Only from current VERIFIED evidence, converted to USC through recorded steps | **None approved**, so costs are unverified |
| Swap | Live MT5 rate and mode. Rollovers are counted from evaluation over an **approved holding assumption**. Triple day comes from MT5. Credits are never counted in favour | **No approved holding assumption**, so `COST_SWAP_HOLDING_NOT_APPROVED` |
| Slippage | Only from current VERIFIED evidence | **None.** Unmodelled slippage is never zero |
| Currency conversion | Recorded steps (USD→USC ×100; JPY profit through price) | USC verified; ZAR fails closed |
| Gaps through the stop | **Not modelled beyond the slippage bound.** The per-trade limit holds to the stop price plus the evidenced slippage only. A weekend or news gap can exceed it | Limitation L1 |
| Holding-period uncertainty | Holding assumption per timeframe, approved by the owner and void after 30 days | Research specification exists (`JOHANNA_M15_HOLDING_PERIOD_RESEARCH_SPECIFICATION.md`). **No policy has been decided. Claude must not invent a maximum holding period.** |

Production `COST_TERMS = CostTerms()` (empty) remains unchanged. `test_production_cost_terms_never_approve` checks that empty terms always give `UNVERIFIED` with no volume.

## 4. Portfolio-level risk

| Item | Implemented | Notes |
|---|---|---|
| Shared currency exposure | Yes | Directional risk per currency is ≤ 1.5% of min(balance, equity) |
| Correlation | Yes | Correlated group risk ≤ 1.5%; \|ρ\| uses a conservative 95% bound ≥ 0.70. With no correlation service, correlation is unknown and never zero |
| Simultaneous opportunities | Yes | Cycle allocation is lower-only |
| Existing positions and pending orders | Yes | Daily used risk counts open positions and pending orders. A stop-limit order is counted at its worse price. No stop-loss means unbounded risk, so no approval |
| Partial availability | Yes | A failed read gives `UNVERIFIED` (§7 rows for positions, orders and deals) |
| Failed instrument is never zero exposure | Today, any incomplete member makes the cycle WAIT | RD-10 isolation with a conservative bound is designed, not implemented |
| Aggregate limits | Yes | Position count ≤ 4 (daily ÷ per-trade); daily 2% |
| Concurrency | Engine evaluations are deterministic under threads (§7) | The decision cycle is still sequential; the concurrent design keeps portfolio steps after the join |

## 5. Limits and controls

| Control | State |
|---|---|
| Per-trade risk 0.5% of equity | Implemented. Fixed policy, not settable from any API |
| Daily risk 2% of min(balance, equity) | Implemented. Realised losses today plus open risk; gains never add allowance |
| **Maximum drawdown / overall loss limit** | **Not implemented.** Needs an owner decision (threshold, reference point such as equity peak or initial balance, reset rule) |
| **Circuit breaker** (consecutive losses, volatility halt) | **Not implemented.** Needs an owner decision. The calendar gives event-risk WAIT, not a halt |
| Maximum concurrent positions | Implemented (4) |
| Instrument restrictions | Three supported instruments; unsupported ones are excluded with a reason (RD-11) |
| Emergency stop | Implemented. Overrides every submission permission (`operating_modes`) |
| Mode permissions | Implemented. Manual / Assisted / Autonomous; Autonomous cannot execute |
| Administrator hard limits and user preferences (RD-5) | **Not implemented in the engine.** Preferences are compared with the fixed policy and never applied, so they cannot weaken it, but a user also cannot choose stricter limits yet. Implementing "the strictest applies" needs the RD-5 build and review |
| Autonomy off does not block manual use | Yes. Manual mode keeps every platform function |

## 6. Calculation specifications

These are defined in the module docstring (`risk_engine.py`, lines 1–114) and reported in every result:
- reference capital;
- trading day;
- entry and stop rules;
- target revalidation;
- spread treatment;
- net reward:risk;
- money per lot (dual method; the larger is used);
- volume (rounded down to the step, never raised to the minimum, capped at the maximum);
- margin;
- final budget recheck;
- classification;
- version evidence (engine version, policy fingerprint, cost-terms version).

**Independent verification needed:** a reviewer should recompute, for each instrument, money per lot, volume and margin from §2's specifications by hand. The worked example in D15 §4 (margin 0.54 USC) is the only hand check recorded so far.

## 7. Adversarial results (new, `tests/test_risk_adversarial.py`, 28 tests, all pass)

The baseline is a synthetic account of 100,000 USC, a pinned clock and synthetic verified costs, giving APPROVED at **1.36 lots** with a loss of 497.76 USC. The property checked: no degradation gives an approval with a larger volume or loss, and a degradation marked "must refuse" never gives an approval.

| Degradation | Result | Check that caught it |
|---|---|---|
| Stale quote | UNVERIFIED | `quote_fresh` |
| Equity / free margin missing | UNVERIFIED | `account_fields` |
| Balance missing | UNVERIFIED | `reference_capital` |
| Insufficient free margin (consistent account) | REJECTED | `free_margin` |
| Positions / orders / deals read fails | UNVERIFIED | `exposure`, `exposure_inputs` |
| Tick value understated / overstated / zero | UNVERIFIED | `account_currency_unit`, `instrument_verified` |
| Contract size wrong (100,000) | UNVERIFIED | `account_currency_unit` |
| Tick size zero / volume step zero | UNVERIFIED | `instrument_verified` |
| Minimum volume above the size | REJECTED | `volume_minimum` |
| Symbol trading disabled | REJECTED | `symbol_trade_mode` |
| Profit calculator missing / disagrees | UNVERIFIED | `mt5_profit_calculator` |
| Margin calculator missing / disagrees | UNVERIFIED | `mt5_margin_calculator`, `margin_reconciliation` |
| Spread widened to 30 pips | not approved | gross reward:risk |
| Production (empty) cost terms | UNVERIFIED, no volume | costs |
| Slippage evidence missing | not approved | costs |
| Floating loss (equity 60,000) | APPROVED at **0.81 lots** (smaller) | sizing follows equity |
| Broker maximum 0.05 | APPROVED at **0.05** (capped, lower risk) | broker cap |
| Duplicate evaluation | identical | — |
| 8 concurrent evaluations | identical to sequential | — |
| Restart (fresh services, same broker state) | identical | — |

The existing Risk Engine tests (about 260 across 11 files) cover each check individually. This matrix adds the cross-cutting property.

## 8. Findings

| Id | Severity | Finding | Proposed action |
|---|---|---|---|
| RE-1 | High (missing control) | No maximum drawdown or overall loss limit | Owner decides threshold and reset; then implement as a mandatory area that can only refuse |
| RE-2 | High (missing control) | No circuit breaker | Owner decides triggers; same pattern |
| RE-3 | Medium | RD-5 stricter per-user preferences are not applied | Implement the "strictest applies" merge (user ≤ administrator ≤ fixed policy), with tests that a preference can never loosen |
| RE-4 | Medium (presentation) | Some `UNVERIFIED` results still carry `sizing.volume` (for example 1.36 when the positions read fails). Plans and the gateway require a fresh APPROVED, so it cannot be acted on, but a reader could mistake it for a size | Label it "not actionable" in every consumer, or null it when status ≠ APPROVED (a behaviour change, so it needs a version bump and review) |
| RE-5 | Limitation | Gap risk beyond evidenced slippage is not modelled; the stop is not a guaranteed maximum | Document in trader-facing text; consider a gap buffer as part of the holding and slippage policy |
| RE-6 | Evidence | Commission, slippage, spread samples and holding assumption are all missing, so no live approval is possible | D15 collection during market hours (owner-run), then owner approval of records |
| RE-7 | Evidence | Standard Cent account type is INDICATED_NOT_CONCLUSIVE | D14 owner confirmation |
| RE-8 | Dependency | ZAR fails closed | RD-6 implementation |
| RE-9 | Dependency | RD-10 isolation is not implemented; an incomplete member forces the cycle to WAIT | Implement RD-10 before concurrency |

No critical safety defect was found in this pass. That is Claude's own assessment and is **not** an independent review.

## 9. Backward compatibility

The tests and documents in this package change no engine behaviour: the version stays 9, and the policy fingerprint and journal schema are unchanged. RE-1 to RE-4 would each change behaviour, so each would need a version bump, review, and owner approval of thresholds.

## 10. Acceptance status (brief §9)

| Criterion | State |
|---|---|
| All approved requirements implemented | **No** (RE-1, RE-2, RE-3; RD-6; RD-10) |
| Calculations independently verified | **No** |
| Broker and cost evidence available | **No** (RE-6, RE-7) |
| Portfolio risk validated | Implemented and tested; not independently validated |
| Relevant automated tests pass | Yes. Repository regression on 2026-12-09: Python 3.13 6,471 passed, 1 skipped; Python 3.11 6,471 passed, 1 skipped; browser 272 passed. |
| No unresolved critical defects | None found by Claude; independent review needed |
| Independent review completed | **No** |
| Owner decisions resolved | **No** (drawdown, circuit breaker, holding policy, D14, cost record approvals) |
| Production readiness documented accurately | This document |
