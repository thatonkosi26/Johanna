# Autonomous baseline readiness report: Johanna, 9 December 2026

> **Document status (added when filed):** delivered in the Claude session of 2026-12-09 and filed unchanged below this note (the closing session-progress line about the running regression has been omitted). Read-only assessment: no code, configuration or production state was changed for it. Superseded in scope (not in findings) by `docs/plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md`, which revises it for the live-trading target. Evidence pointers refer to the repository as of tree `587bffb0…` / `1669a1dd…` (see `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md` §13).

Written for: you, as Johanna's owner, deciding what the autonomous baseline needs.

## Summary

Johanna is **not yet an autonomous baseline**, and the missing piece isn't cost data. The analysis, strategy, risk and decision logic is built and well tested. What's missing is the autonomous part: nothing runs the M15 four-strategy decision cycle on its own.
- **Decision cycle on request only.** The full four-strategy pipeline runs only when you ask from the dashboard. That was a design decision (DD-05: no loop, no timer).
- **Shadow scheduler too narrow.** The only scheduler covers H1/H4/D1 and only TC2's T6 candidate. It is switched off.
- **Production journal can't store cycles.** It's at schema v6, so decision cycles can't be saved durably (v7 is staged).
- **No automatic worker restart.** A failed background worker isn't restarted.

On your clarification: exact Exness costs are **not** a baseline blocker. One consequence matters, though. With costs empty, every proposal is UNVERIFIED, so every final decision is NO_TRADE. The baseline can run, rank and record opportunities, but it can never produce a REVIEW_MANUAL decision until some cost evidence is approved through D16. That is correct fail-closed behaviour; it means a baseline built now will be a NO_TRADE and research-recording baseline.

The evidence below is code inspection plus tests on synthetic data. Today's full regression: Python 3.13 passed all 6,453 tests (1 POSIX-only skip). The Python 3.11 run broke when the disk filled and is being re-run. No autonomous production run has ever happened, and none could, given the gaps above.

## Objective by objective

| # | Objective | Status | Main modules / tests | Evidence | Remaining gap | Blocks the baseline? |
|---|---|---|---|---|---|---|
| 1 | Market-data collection and data quality | **Implemented** | `collectors.py`, `market_data.py`, `live_market.py`, `quality.py`, `analysis/snapshot.py`, `analysis/window.py`, `analysis/closure.py`; about 107 test functions (collectors, quality, ingestion, snapshot, data integrity, the 106-test closure contract) | Every analysis takes a fresh snapshot validated by T4 (freshness, gaps, duplicates, closure); failures are recorded, not repaired. The collector runs as a backend worker with a lock | Broker clock-skew distribution never measured (availability only); legacy collector timestamp-label issue (D9) not corrected; M15 historical depth unresolved (D-EV items) | **No.** Live validation is fail-closed; history gaps affect research, not live decisions |
| 2 | Opportunity detection across TC2, BR1, RR3, LS1 | **Implemented, provisional parameters** | `analysis/strategy_trend.py`, `strategy_breakout.py`, `strategy_range.py`, `strategy_sweep.py`, `analysis/strategies.py`; about 186 test functions (strategies, integration, orchestration, Phase 3 closure, records) | All four run in one analysis; a failure in one strategy is contained; genuine BR/RR/LS paths reach a Risk Engine proposal (Gate8) | BR, RR and LS parameters are accepted only as `PROVISIONAL_UNVALIDATED` (D6); no empirical validation. **Detection runs only when an analysis is requested** | **Parameters: no** (defer to evaluation). **On-request trigger: yes** (see B1) |
| 3 | Coordination and opportunity ranking | **Implemented** | `strategy_coordination.py` (coordinator v2), `opportunities.py`, `risk_allocation.py`; about 151 test functions in the R-Phase 4/5 and allocation suites | Coordinator v2 has no voting or priority. A defect blocks every preference (`EVALUATION_INCOMPLETE`). Ranking is deterministic and order-independent; combined risk of simultaneous approvals is checked and can only lower permission | No ranking quality evidence: there are no outcomes to calibrate against | **No** |
| 4 | Deterministic Risk Engine | **Implemented** (version 9) | `risk_engine.py`, `risk_service.py`; thousands of tests (risk, shadow and decision suite: 3,163 passed today) | Clock-pinned tests (P6.2b.10), consistency checks, identity binding (G9R-I1), cost-inclusive sizing; the version is part of every result and every shadow key | Version 9 isn't deployed (the running backend predates it); G9R-I1 awaits your acceptance | **No.** Deploying it is a restart (D3), not missing work |
| 5 | Fail-closed handling of missing costs and data | **Implemented and verified** | `cost_gate.py`, `cost_evidence.py`, `risk_engine._net_gate`, `_swap_cost`; cost-gate suite, cost-evidence suite, risk safeguards, P7 risk-intelligence suite | Today's investigations: missing, malformed or unavailable costs are never zero; empty costs give UNVERIFIED with reason codes; the swap formula matches independently for all three Exness Cent symbols | Exact cost values (deferred, as you asked) | **No** |
| 6 | Autonomous decision generation, including NO_TRADE | **Implemented, but only on request** | `decision_cycle.py`, `final_decision.py`; 27 final-decision tests, pipeline, completeness and API tests | `resolve` defaults to NO_TRADE and can only keep or lower permission (NO_TRADE, WAIT, REJECT, REVIEW_MANUAL) | **No autonomous trigger** (DD-05). With empty costs, the output is always NO_TRADE | **Yes** (B1). The always-NO_TRADE outcome is not a blocker |
| 7 | Durable journaling and reproducibility | **Partly implemented** | `journal_store.py`, `decision_journal.py`, the cycle journal in `decision_cycle.py`, `backups.py`, `replay/`; journal, decision-journal, v7 and backup tests | Append-only journal with an audit chain and triggers. Decisions record their versions (analysis, decision, risk) and fingerprints. Replay framework is hardened (synthetic) | **Decision cycles need schema v7, which isn't installed in production** (v6); cycles there return `not_installed`. Backups exist but have no schedule | **Yes** (B2), for the cycle journal |
| 8 | Continuous operation, monitoring, recovery | **Infrastructure only** | `services.py`, `shadow_evaluation.py`, `operations.py`, `instance_lock.py`, `notifications.py`, `broker_monitoring.py`; about 109 shadow and 110 operations/journal test functions | Shadow scheduler: audited enable record, resumes after restart, records missed windows. One backend per data folder (crash-safe lock). Readiness report lists blocking reasons | Shadow scheduler **OFF** and limited to H1/H4/D1 and TC2. **Failed workers are not restarted automatically** (`services.py`). Notifications are dashboard-only and not wired up; broker monitoring not activated; no scheduled backups | **Yes**, the scheduler scope and worker restart (B1, B3). Notifications and broker monitoring: **no** |
| 9 | Separation of research, manual review and execution | **Implemented** | `autonomy.py`, `domain.execution.DisabledExecutionService`, `activation.py`, `final_decision.py`, `trading_config.py`; autonomy- and activation-policy tests | Execution is hard-disabled in code with no setting to enable it. REVIEW_MANUAL "authorises no execution". Saved preferences are never enforced | None for the baseline | **No** |

## Essential baseline blockers

| ID | Blocker | What closing it takes | Needs your decision |
|---|---|---|---|
| **B1** | No autonomous M15 four-strategy decision cycle. The cycle is on request only (DD-05); the shadow scheduler covers H1/H4/D1 and TC2 only, and is OFF | A scheduled decision cycle on M15 candle closes for all four strategies, reusing the shadow scheduler's window, dedup and recovery design. New, scoped work: design, tests, review | Reverse or amend DD-05, then decide to activate (the scheduler is your decision) |
| **B2** | Decision cycles can't be journaled in production (v7 staged, production at v6) | Authorised production migration to v7, with a pre-migration backup | Migration approval |
| **B3** | No recovery for failed workers | Supervised restart with a limit and backoff, an operator-visible alert (the local dashboard inbox is enough), and a scheduled backup | Approval of the supervision design; backup schedule |
| **B4** | The running backend predates this work (version 9, G9R-I1, the workbench, diagnostics) | Your restart (D3), after acceptance | Acceptance and restart |

## Safe to defer to the evaluation stage

- **Exact costs:** Exness spread, commission, swap and slippage values (D15) and holding periods. The baseline stays NO_TRADE and records cost-unverified opportunities until then.
- **Parameters and validation:** BR, RR and LS parameter validation and tuning (the D6 plan is ready), replay runs, M15 history coverage (D-EV-2/-3/-5/-11/-17/-19, D11, D12).
- **Ranking:** calibrating it against outcomes.
- **Operations extras:** broker monitoring and reconciliation, notifications beyond the dashboard, multi-timeframe (H4) context use.
- **Test-only issue:** the `ERR_NO_BUFFER_SPACE` browser intermittents affect the test harness, not the backend.
- **Acceptance records:** DQ-A, D1 and D2 acceptances (not needed for the baseline to run), and D14 confirmation.

## One decision to make early

Do you want the baseline to be able to produce **REVIEW_MANUAL** decisions? If yes, some cost evidence must be approved through the existing D16 pathway. That evidence would be real and marked provisional where appropriate, but never invented, and it doesn't have to be calibrated. Even a conservative approved commission, slippage bound and holding period would let proposals reach APPROVED_FOR_MANUAL_REVIEW without weakening any gate. If no, the baseline runs as a NO_TRADE research recorder until the evaluation stage. Both are safe; they produce different baselines.

## Recommended order

1. Accept and deploy the current work (B4).
2. Approve the v7 migration (B2).
3. Scope B1 and B3 as one implementation task.
4. Activate after a supervised trial.

No changes were made for this report.
