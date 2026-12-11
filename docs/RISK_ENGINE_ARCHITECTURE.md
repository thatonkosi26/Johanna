# Risk Engine architecture: manual orders (2026-12-10)

Status: implemented in the working copy. Execution stays disabled:

- no `order_send` path is reachable in production;
- the production gateway has no adapter and is not activated;
- `COST_TERMS` is empty;
- every owner decision is open.

Nothing here has been independently reviewed (RD-13). The review package is
`docs/reviews/2026-12-10_INDEPENDENT_REVIEW_PACKAGE_B_E.md`.

## 1. Components

```mermaid
flowchart LR
  UI[Trader: Trading page / Positions] -->|validate, confirm, submit| MT[ManualTradingService]
  MT -->|RiskInputs| RE[Risk Engine<br/>risk_engine.py]
  MT -->|issue / redeem| CB[Confirmation book<br/>single use, bound]
  MT -->|submit / change| GW[BrokerGateway]
  GW --> LED[(manual_orders.sqlite3<br/>append-only events)]
  GW -.->|adapter: none in production| BRK[(Broker)]
  RS[RiskService] --> RE
  RP[RiskPolicyService<br/>owner versions] --> RS
  GR[GuardrailService] --> RS
  EV[Event risk<br/>calendar] --> RS
  ACC[Account intelligence<br/>MT5 LIVE + provenance] --> RS
  BH[BrokerHistoryService<br/>read-only MT5 deals] --> GR
  BH --> RP
  AUD[(Security audit<br/>hash-chained)] 
  MT --> AUD
  WS[Workspace API] --> RP
  WS --> AUD
```

| Area | Module | What it decides |
|---|---|---|
| A. Account intelligence and validation | `risk_engine._manual_account*`, `_manual_account_identity` | LIVE MT5 account, verified fields, and the expected account profile (M-6) |
| B. Position sizing | `risk_engine` sizing, `manual_order.permitted_volume` | Exactly the requested volume. Never increased; a lower permitted maximum is offered explicitly. Cent/JPY contract handling; fails closed. |
| C. Drawdown | `_manual_drawdown`, `RiskPolicyService` | Worst-case equity against the daily and overall limits (M-1) |
| D. Spread, slippage, execution quality | `_manual_spread`, gateway `_filled` | Spread limit (M-2), deviation (M-3), recorded slippage and fill share |
| E. Stop-loss and take-profit | v9 construction, `position_rules` | Stop-loss required; never removed or loosened; v9 take-profit rule (M-4); no holding-period rule |
| F. Portfolio exposure | existing exposure checks | Currency and correlated risk, including open positions and pending orders |
| G. Margin and broker feasibility | MT5 calculator checks | Margin, free margin, volume step, stops level, freeze level |
| H. Costs and swap | v9 `costs` | `COST_TERMS` empty, so unverified (M-7) |
| Guardrails | `risk/guardrails.py`, `_manual_guardrails` | Daily and weekly loss, daily profit target, trades per day, trading window, consecutive losses (restrict only) |
| Event risk | `_manual_event_risk` | High-impact event window fails; unreadable calendar is unverified |

`MANUAL_REQUIRED_CHECKS` now includes `daily_drawdown`, `account_identity`, `guardrails` and
`event_risk`. A missing or unverified required check makes the verdict `UNVERIFIED`, and no
confirmation can be issued.

## 2. Manual workflow (steps 1–14)

```mermaid
sequenceDiagram
  participant T as Trader
  participant P as Trading page
  participant M as ManualTradingService
  participant R as Risk Engine
  participant G as BrokerGateway
  T->>P: symbol, side, volume, SL, TP
  P->>M: POST /manual/validate (sends nothing)
  M->>R: fresh inputs (MT5 quote, account, policy, guardrails, events)
  R-->>P: APPROVED_FOR_MANUAL_REVIEW / REQUIRES_REVIEW / BLOCKED / REJECTED + reasons
  T->>P: Review
  P->>M: POST /manual/confirm
  M->>R: re-validate
  M-->>P: confirmation token (single use, bound to order + account + user + exact bid/ask, expiry M-5)
  T->>P: Confirm and send
  P->>M: POST /manual/submit {token, confirm:true}
  M->>M: permission check, audit record (required)
  M->>R: re-validate immediately
  M->>G: submit(authorisation)
  G->>G: blockers (activation, adapter, unresolved orders, identity)
  G-->>P: NOT_SENT (production) / SENT → FILLED / PARTIALLY_FILLED / REJECTED_BY_BROKER / UNCERTAIN
```

The confirmation has no price tolerance: a new bid/ask means review again. Each user needs an
explicit manual-execution permission, which is off by default.

## 3. Status model

| Status | Meaning | Ledger state |
|---|---|---|
| REJECTED | The Risk Engine refused the order | (not recorded) |
| BLOCKED | Required information is unverified | (not recorded) |
| REQUIRES_REVIEW | Only the volume exceeds the permitted maximum; a lower volume is offered | (not recorded) |
| APPROVED_FOR_MANUAL_REVIEW | Passed every check | (not recorded) |
| APPROVED_FOR_CONFIRMATION | Confirmation issued | (not recorded) |
| SUBMISSION_PENDING | Recorded, about to send | PENDING |
| SUBMITTED | Sent, no result yet | SENT |
| PARTIALLY_FILLED / FILLED | Broker result | PARTIALLY_FILLED / FILLED |
| REJECTED_BY_BROKER | Broker refused | REJECTED_BY_BROKER |
| UNCERTAIN | Result unknown; **never resent** | UNCERTAIN |
| RECONCILIATION_REQUIRED | The broker view differs from the ledger | RECONCILIATION_REQUIRED |
| CLOSED | The position is closed at the broker | CLOSED |

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> SENT
  PENDING --> NOT_SENT
  SENT --> FILLED
  SENT --> PARTIALLY_FILLED
  SENT --> REJECTED_BY_BROKER
  SENT --> UNCERTAIN
  UNCERTAIN --> FILLED
  UNCERTAIN --> PARTIALLY_FILLED
  UNCERTAIN --> NOT_EXECUTED
  FILLED --> CLOSED
  FILLED --> RECONCILIATION_REQUIRED
  PARTIALLY_FILLED --> CLOSED
  PARTIALLY_FILLED --> RECONCILIATION_REQUIRED
  RECONCILIATION_REQUIRED --> FILLED
  RECONCILIATION_REQUIRED --> PARTIALLY_FILLED
  RECONCILIATION_REQUIRED --> CLOSED
```

Transitions are enforced in `ManualOrderLedger.transition`. Events are append-only (triggers),
and orders are never deleted. `PENDING`, `SENT`, `UNCERTAIN` and `RECONCILIATION_REQUIRED` are
unresolved: while any exists, the gateway refuses new orders and new position actions
(`UNRESOLVED_ORDERS`). An unreadable ledger counts as one unresolved order.

## 4. Drawdown (M-1)

- **Worst-case equity** = equity − this order's final loss − open-position risk to stop −
  pending-order risk to stop.
- **Daily:** (daily reference − worst case) / daily reference ≤ `daily_drawdown_pct`. The daily
  reference is the verified balance less the realised P&L since 00:00 SAST: the trading day's
  starting balance. It is rebuilt from broker history, so a restart never resets it.
- **Overall:** against `overall_drawdown_pct`, measured from either a fixed amount or the
  high-water mark. The high-water mark is the highest equity observed since the policy version
  was saved, kept append-only per account in `risk_policy.sqlite3`.
- Unset limit: the check is unverified (M-1 open). Missing reference or equity: unverified.

## 5. Guardrails versus drawdown

Guardrails (`/guardrails/today`) are the trader's daily discipline rules. They are set in
Configuration, and an empty value is not applied. They use **realised, broker-verified**
results only: MT5 deal history, with a 35-day lookback so that positions opened before the
period count. They can only restrict: they hold opportunities (temporary WAIT restrictions in
the final decision) and block manual orders. When a guardrail cannot be evaluated, it is
`GUARDRAIL_UNVERIFIED`, never clear. M-1 drawdown is a Risk Engine limit on worst-case equity.
The two are deliberately separate.

## 6. Position changes and reconciliation

- `POST /manual/positions/validate` and `/manual/positions/change` (`confirm: true`).
- `position_rules.check_modification` refuses removing or loosening a stop-loss.
  `check_close` needs the M-3 deviation.
- Each change requires:
  - the user's permission;
  - a fresh Risk Engine re-check;
  - `MANUAL_POSITION_CHANGE` written to the audit first (required);
  - a gateway idempotency key and an append-only action ledger.
- `POST /manual/reconcile` (administrator): resumes PENDING/SENT/UNCERTAIN orders and pending
  position actions, and compares filled positions with the broker's open tickets. It is
  read-only at the broker and never resends.
- `POST /manual/orders/<id>/resolve` (administrator; reason ≥ 10 characters; audited):
  marks an UNCERTAIN order as NOT_EXECUTED only after a fresh lookup returns not found. In
  production there is no adapter, so the lookup is unavailable and nothing is resolved.

## 7. Recovery and failure handling

| Failure | Behaviour |
|---|---|
| MT5 not LIVE | Account fields unverified; verdict BLOCKED |
| Policy store unreadable or invalid | `ManualOrderPolicy()` (all open); verdict BLOCKED |
| Guardrails raise | `GUARDRAIL_UNVERIFIED` |
| Calendar unreadable | event risk unverified |
| Audit write fails | submission and position change refused |
| Broker times out after send | UNCERTAIN; never resent; reconcile |
| Ledger unreadable | counts as unresolved; new orders refused |
| Restart | references rebuilt from broker history and the HWM store; unresolved orders resumed only by explicit reconciliation |

## 8. User interface

| Page | What it shows |
|---|---|
| Trading | Chart (TradingView, display only), compact ticket with the Risk Engine verdict, figures (risk, margin, costs), the lower permitted volume, blocking reasons, risk verdict, active plan, positions and orders |
| Home | Risk verdict first, today's discipline, account, positions (from the broker when MT5 is live) |
| Risk Protection | Verdict, today's discipline, drawdown meters, all rules (in a disclosure) |
| Positions | Broker positions with protection, orders placed through Johanna, journal records, broker sync |
| Admin → Manual Order Risk Policy | Owner decisions, versioned with a reason |
| Admin → Orders & Reconciliation | All manual orders, run reconciliation, resolve UNCERTAIN |

A verdict is never "clear" while anything is unverified. Blocking reasons are written out,
never shown only in a tooltip.

## 9. Tests

| Kind | Suites |
|---|---|
| Unit | `test_risk_manual_order.py`, `test_risk_policy.py`, `test_guardrails.py`, `test_execution_lifecycle.py`, `test_trader_journal.py`, `test_risk_overview.py`, `test_chart_frame.py` |
| Integration | `test_manual_execution.py` (simulated broker), `test_execution_lifecycle.py` (`PositionBroker`), workspace API suites |
| Adversarial | stale confirmation, reused token, changed price, unresolved ledger, audit failure, loosened stop, unreadable stores, wrong account, chart isolation |
| Compatibility | `guardrails=None` leaves the final decision byte-identical; the v9 strategy path is unchanged; full regression on 3.11 and 3.13 |
| Browser | `test_browser_order_ticket.py`, `test_browser_trading_workspace.py`, `test_browser_trader_review.py`, existing suites |
