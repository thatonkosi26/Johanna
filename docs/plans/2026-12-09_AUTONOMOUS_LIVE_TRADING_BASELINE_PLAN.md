# Autonomous live trading baseline: implementation plan

> **Document status (added when filed):** delivered in the Claude session of 2026-12-09 and filed unchanged below this note (the closing session-progress line about the running regression has been omitted). **A plan only: nothing in it is implemented or authorised.** Execution remains hard-disabled in code; no MT5 connection, credential access, order, migration, deployment or scheduler activation was made. It revises `docs/plans/2026-12-09_AUTONOMOUS_BASELINE_READINESS_REPORT.md` for the live-trading target.

Written for: you, as Johanna's owner, deciding what must be built and proven before you authorise the first real trade on your Exness Standard Cent account.

## How the plan is structured: two separate gates

- **Gate A, implementation ready.** Everything below is built, tested, independently reviewed and accepted. The system runs autonomously on your real account in **dry-run mode**: it decides, sizes and prepares orders, and records exactly what it would have sent, but sends nothing.
- **Gate B, live authorisation.** A separate, explicit, recorded decision by you, taken after reviewing the Gate A evidence. It turns on order submission at deliberately reduced limits. Nothing in Gate A can reach Gate B by itself.

Execution is hard-disabled in code today (`autonomy.py`; `DisabledExecutionService` in `domain/execution.py`). There is no setting that turns it on. The MT5 adapter has no order functions, and several tests check that `order_send` is absent:
- `test_mt5_adapter.py:132`;
- `test_account_intelligence.py:446`;
- `test_market_analysis.py:644`;
- `test_mt5_cost_collector.py:255`.

Adding execution means deliberately replacing those tests with stricter ones. That change needs your approval and must not weaken the tests.

## Workstreams

### W1. Autonomous M15 decision scheduling (TC2, BR1, RR3, LS1)
- **Existing:**
  - `decision_cycle.py` runs the full cycle: four strategies, coordinator v2, the Risk Engine, ranking, allocation and the final decision. It runs only on request (design decision DD-05).
  - The shadow scheduler (`shadow_evaluation.py`) brings the right machinery: candle-close windows on the broker clock, start delay and deadline, dedup keys, missed-window records, resume after restart, an audited enable record. Its scope is H1/H4/D1 and TC2 only, and it is OFF.
- **Missing:** a decision scheduler that runs one cycle per M15 close for all three symbols.
  - Each window is processed exactly once, keyed by symbol, M15 close and the analysis, decision and risk versions.
  - It runs in dry-run mode until Gate B.
  - It never queues more than one cycle at a time behind dashboard reads.
- **Dependencies:** DD-05 amended; W2 (the journal); W3 (supervision).
- **Tests and evidence:**
  - Window maths across daylight-saving and weekend boundaries.
  - Exactly-once processing across restarts.
  - Missed-window recording.
  - Contention with the dashboard.
  - A supervised dry-run of at least two trading weeks with no missed or duplicated windows.
- **Your decision:** amend DD-05; approve activating the scheduler.

### W2. Decision-cycle journaling and the v7 migration
- **Existing:** v7 cycle tables are staged (`DecisionCycleJournal`); production is at v6. The journal is append-only with an audit chain, migrations take pre-migration backups, and the R-Phase 4/5 v7 tests cover it.
- **Missing:**
  - The v7 migration in production.
  - Order and position tables, which become **v8** (see W10).
  - A migration rehearsal on a copy of the production journal, made by you.
- **Tests and evidence:**
  - A migration test from v6 to v7 to v8 on a synthetic journal.
  - A rehearsal report on the production copy: integrity check, audit chain, row counts before and after.
  - Rollback from the pre-migration backup.
- **Your decision:** approve each production migration.

### W3. Supervision, recovery, monitoring and backups
- **Existing:**
  - `services.py` tracks worker state but **does not restart failed workers**.
  - `instance_lock.py` allows one backend per data folder (crash-safe).
  - `operations.py` reports readiness.
  - Notifications are dashboard-only and not wired up (`notifications.py`).
  - Backups exist but nothing schedules them (`backups.py`).
- **Missing:**
  - A supervisor that restarts failed workers with a cap and backoff, and escalates to **trading disabled** after repeated failure.
  - A heartbeat and watchdog for the decision scheduler.
  - Automatic notifications for failures, kill-switch events, ambiguous orders and reconciliation mismatches. The dashboard inbox is the minimum; an external channel is optional and separate.
  - Scheduled backups.
  - Running the backend as a Windows service, or an equivalent that survives reboot and logoff.
- **Tests and evidence:**
  - Fault injection: worker crash, MT5 disconnect, journal locked, disk full (today's incident shows this matters).
  - The restart cap leads to trading disabled.
  - Backups validated with `validate_pair`.
  - A free-disk-space threshold check.
- **Your decision:** the supervision policy, backup schedule, notification channel and how the backend is hosted.

### W4. MT5 connectivity and account validation
- **Existing:**
  - A serialised MT5 worker, with `account_intelligence.py` validating the account and each symbol.
  - Checked fields:
    - currency USC and the cent factor of 100, confirmed against tick values;
    - leverage, stop-out mode and margin;
    - digits and point;
    - volume minimum, step and maximum;
    - filling modes, trade mode, freeze and stops levels.
  - Identifiers are kept off the record; credentials stay in the MT5 terminal, never in Johanna.
- **Missing:**
  - **Account pinning:** before any order, verify the account is the expected real Standard Cent account, using a stored hash of login and server, never the raw values. On mismatch, refuse.
  - Checks before every order: trade permissions (`trade_allowed`, `trade_expert`), the symbol trade mode is full, the market is open, the quote is fresh.
  - Leverage 1:2000 treated as information only. Sizing stays risk-based, and the margin check keeps using MT5's own margin calculator (which reflects Exness margin increases around news and weekends).
  - Confirm the stop-out level from `account_info`.
- **Tests and evidence:** fake-MT5 tests for every refusal; one read-only validation report from your real account, made only when you authorise that read.
- **Your decision:** authorise a read-only MT5 validation run; approve the account-pinning method.

### W5. Order submission, reconciliation, fill verification and duplicates
- **Existing:** `OrderIntent`/`ExecutionService` contracts; read-only reads of positions, orders and deals; P6.3 reconciliation logic for manual trades (`reconciliation.py`); shadow intents (`shadow_intents.py`).
- **Missing:** a live execution service behind the autonomy policy:
  1. **Record before sending.** The order intent is written durably first (`PENDING_SUBMIT`, with a unique ID) before `order_send`.
  2. **Pre-send check.** `order_check`, then the same Risk Engine result re-verified: version, expiry, quote drift within tolerance, and the kill switch off.
  3. **One controlled send.** `order_send` (market deal), with magic number and comment carrying the intent ID, the symbol's filling mode and a maximum price deviation.
  4. **Confirmation by reconciliation.** A fill counts only when broker history shows the deal (deals and positions matched by magic number and comment), not on the response alone.
  5. **Duplicate prevention.**
     - One open intent per symbol and decision window.
     - Never resend automatically after an ambiguous result.
     - At startup, reconcile every `PENDING_SUBMIT` against broker history before any new order.
- **Tests and evidence:**
  - A fake MT5 that simulates the outcomes: success, requote, rejection, timeout, a response lost after the fill, and a duplicate after restart.
  - Property tests showing at most one position per intent.
  - Dry-run logs comparing prepared orders with what would have been sent.
- **Your decision:** approve the execution design and the replacement of the `order_send`-forbidden tests.

### W6. Position management and interruption recovery
- **Existing:** the Risk Engine builds the stop-loss and take-profit (structure-based, 1:2 gross minimum, rounded to the tick); invalidation is defined per strategy.
- **Missing:**
  - Stop-loss and take-profit placed broker-side with the order, or set immediately afterwards and verified. If a stop-loss can't be confirmed within a timeout, close the position.
  - Exit rules: stop-loss, take-profit and strategy invalidation. Whether the swap holding period becomes a **time exit** needs your decision; today it is only a cost assumption.
  - Startup recovery: reconcile open positions against the journal. An unknown position (not Johanna's magic number) is never touched. A Johanna position with a missing stop-loss gets it restored, or is closed under a defined rule.
  - The broker's stops and freeze levels respected.
- **Tests and evidence:** interruption at every stage (before sending, after sending, after the fill but before stop-loss confirmation); a stop-loss lost at the broker; a manual change by you.
- **Your decision:** exit policy (time exit yes or no; trailing none for the baseline); how to treat your own manual trades on the same account.

### W7. Risk controls, sizing and exposure
- **Existing (Risk Engine version 9):**
  - 0.5% per trade and 2% daily, at most 4 open positions.
  - Currency and correlated-group limits, combined risk for simultaneous approvals.
  - Cost-inclusive sizing rounded down to the volume step and never raised to the minimum.
  - Margin checked through MT5's own calculator.
  - Fail-closed throughout.
- **Missing:**
  - A **live-launch risk profile**: lower limits for the first period (for example 0.25% per trade, 1 open position, 1% daily). It is fixed in code and versioned, never a preference.
  - A drawdown circuit breaker (for example, stop for the day at −2% realised; disable trading at an equity drawdown limit).
  - Re-checking the limits against **actual broker positions** immediately before each send.
- **Tests and evidence:** limit-boundary tests; the circuit breaker; small-equity behaviour (a USC balance where 0.01 lot exceeds 0.5% must give no trade, never a forced minimum lot).
- **Your decision:** launch limits, drawdown thresholds and when to step up to the full profile.

### W8. Minimum defensible cost handling
- **Already in place:**
  - **Spread** is read live (counted once, inside the prices).
  - **Swap** is read live from MT5 and verified correct for all three symbols today.
  - Missing costs are never zero.
  - The D16 pathway and DQ-A workbench exist.
- **Minimum to approve through D16:** real or explicitly conservative values, never invented ones. Without them every proposal stays UNVERIFIED and **nothing can trade**.
  1. **Commission:** Standard Cent is understood to charge none. The evidence is the contract specification plus an account statement showing zero commission on a real deal, approved as such.
  2. **Slippage bound:** a conservative user-set bound labelled provisional, such as the 1.5-pip provisional figure, approved explicitly.
  3. **Holding period for M15:** needed whenever the swap is a cost.
  4. The triple-swap day, transcribed from MT5.
- Calibration against your real fills comes later and replaces these values through the same pathway.
- **Tests and evidence:** the five swap test areas (already drafted, added after this regression); a gate test showing approved provisional evidence is labelled, expires and is re-checked.
- **Your decision:** approve each cost record through D16. This is the only route; nothing bypasses it.

### W9. Rejected, partial, delayed and ambiguous orders
- **Missing:** an explicit order state machine:
  - `INTENDED → CHECKED → SUBMITTED → {FILLED, PARTIAL, REJECTED, EXPIRED, AMBIGUOUS}`.
  - **Rejection:** recorded with the return code; no retry for risk or validation codes; at most one bounded retry for a requote or price-off, only if the Risk Engine result is still valid.
  - **Partial fill:** keep the partial position, stop-loss and take-profit on the filled volume, no top-up.
  - **Delay or timeout:** becomes AMBIGUOUS.
  - **Ambiguous:** this symbol is blocked until reconciliation settles it; the user is notified; never resent automatically.
- **Tests and evidence:** every MT5 return-code group; injected timeouts; partial fills.
- **Your decision:** retry policy.

### W10. Persistent audit records
- **Existing:**
  - Append-only journal with an audit chain.
  - Decisions record their versions and fingerprints.
  - The logbook and reconciliation keep identifiers hashed (HMAC).
- **Missing (journal v8):**
  - Order intents, every broker request and response with identifiers hashed, fills, position changes, stop-loss and take-profit changes.
  - Kill-switch and authorisation events.
  - Failures.
  - Everything linked: decision → intent → order → deal → position → exit.
- **Tests and evidence:** append-only triggers; chain verification; reconstructing a full trade from records alone.
- **Your decision:** approve the v8 schema and its migration.

### W11. Emergency stop, disablement and recovery
- **Existing:** execution is disabled in code.
- **Missing:**
  - A persisted, audited **kill switch**, checked before every send. It can be set from the dashboard, from a local command-line command and automatically (circuit breaker, supervisor escalation, reconciliation mismatch).
  - "Disable new entries" and "flatten all Johanna positions" as separate actions; flattening needs confirmation.
  - Re-enabling only by you.
  - A safe-start rule: after any restart the system comes up with trading disabled until reconciliation is clean.
  - A written recovery runbook.
- **Tests and evidence:** a kill switch triggered during each order state; restart while it is engaged; a recovery drill.
- **Your decision:** kill-switch triggers and who can re-enable.

### W12. Operational readiness and acceptance criteria (Gate A, then Gate B)
- **Existing:** `operations.readiness` lists the blocking reasons; the full regression on both Python versions; independent reviews.
- **Gate A criteria:**
  - W1–W11 implemented, independently reviewed and accepted.
  - Full regression clean on both Python versions under the D1 policy.
  - Ruff clean.
  - Migrations rehearsed.
  - Fault-injection suite passing.
  - A dry-run on your real account of at least two trading weeks:
    - every window processed once;
    - prepared orders pass `order_check`;
    - no unhandled errors;
    - recovery after at least one deliberate restart.
- **Gate B criteria (your decision):**
  - Review of the dry-run report.
  - Cost records approved through D16.
  - Launch risk profile confirmed.
  - Kill switch tested.
  - Account pinning verified.
  - A written authorisation recorded in the journal, naming the code version, the risk profile and the scope (symbols and maximum volume).

## Prioritised sequence

| Step | Work | Why this order | Your approvals |
|---|---|---|---|
| 0 | Finish the current closure: Python 3.11 rerun, swap tests, closure report; accept G9R-I1, DQ-A, D1, D2 | A clean base | Acceptances |
| 1 | Deploy the current code (D3) and run the v7 migration rehearsal, then the migration (W2) | Everything else journals into v7/v8 | Restart; migration |
| 2 | W3 supervision, backups, disk-space guard, notifications | Must exist before anything runs unattended | Supervision policy |
| 3 | W1 M15 scheduler in dry-run, plus the W10 decision-side records | Starts the autonomous baseline at no risk | DD-05 amendment; activation |
| 4 | W8 minimum cost records through D16 | Without them every proposal stays UNVERIFIED and nothing can ever be approved | Each D16 approval |
| 5 | W4 account pinning and the read-only validation run | Proves it is the right account and symbols | Read-only MT5 authorisation |
| 6 | W7 launch risk profile and circuit breakers; W11 kill switch | Safety controls before any order code | Limits, triggers |
| 7 | W5, W9, W10 (v8): order state machine, write-ahead intents, reconciliation, against the fake MT5 only | The core execution logic, fully simulated | Execution design; test replacement; v8 schema |
| 8 | W6 position management and interruption recovery | Completes the trade lifecycle | Exit policy |
| 9 | Dry-run on the real account, at least two weeks (Gate A) | Real conditions, no orders | — |
| 10 | Gate B review and explicit authorisation, at launch limits | First real trade | **Your written authorisation** |

## Before you can authorise the first real trade

1. Steps 0–9 are complete, with independent review and your acceptance of each workstream.
2. A clean dry-run report from your real account.
3. Minimum cost records approved through D16 (commission, slippage bound, M15 holding period).
4. Launch risk limits, circuit breakers and the kill switch tested.
5. Account pinning verified.
6. Your recorded Gate B authorisation.

Until all six exist, Johanna can decide and record autonomously, but cannot send an order.

## Assumptions to check, not taken as fact

- **Commission:** I've assumed Standard Cent charges none; it needs evidence from your statements.
- **Market execution:** I've assumed it accepts stop-loss and take-profit on the order request; it must be confirmed with `order_check` on your terminal.
- **Leverage:** Exness can change it dynamically around news and weekends, which is why margin must keep coming from MT5's own calculator.

**Nothing was changed for this plan.**
