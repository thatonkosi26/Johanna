# Manual real-account trading through Johanna: design, milestones and test plan

Date: 2026-12-09.

**Status:** plan. Nothing is implemented, reviewed, connected or activated.

**Authority:** the owner's "Authorised workstream — real-account manual trading through Johanna" (2026-12-09). In the owner's words, that approval "authorises development of this pathway. It does not authorise immediate placement of an order, autonomous execution, or bypassing the readiness review."

## 0. Boundaries that stay in force until their milestone

| Boundary | Lifted at |
|---|---|
| No connection to MT5 or the real Exness account, including read-only (RD-15) | D, started explicitly by the owner |
| Real order submission switched off (hard activation flag, default off, audited) | F, explicit owner confirmation |
| Autonomous execution refused at the execution boundary; scheduler locked (RD-12) | Never in this workstream |
| Production `COST_TERMS` empty; no cost assumed zero | Owner approval of D15/D16 evidence (separate) |
| No production journal migration without approval | Each schema change is proposed separately |
| No Git operations, deployment or service restarts | Separate authorisation |
| Claude does not sign off B or E (RD-13) | Independent reviewer |

## 1. Architecture

```
Manual order ticket (web/trader/manual_order.js)
   │  inputs: instrument, side, volume, SL, TP (market execution only in v1)
   ▼
POST /api/manual/validate ─► ManualOrderService.validate()
   │   reads: live quote, account summary, instrument spec, positions, orders, deals,
   │          correlations, cost gate (the same readers the Risk Engine already uses)
   ▼
Risk Engine plan_trade(RiskInputs(manual_order=...))   ◄── the ONE engine (v10)
   │   APPROVED_FOR_MANUAL_REVIEW | REJECTED | UNVERIFIED, plus every blocking reason
   ▼
Validation token = HMAC(order fingerprint), short expiry
   │   fingerprint = account identity, symbol, side, volume, SL, TP, quote (bid/ask/time),
   │                 spread, policy fingerprint, cost-terms version, risk result digest
   ▼
Confirmation dialog (exact order) ─► POST /api/manual/submit {token, request_id, confirm:true}
   ▼
ManualExecutionService.submit()
   1. re-validate NOW through the Risk Engine; fingerprint must be identical, else
      CONFIRMATION_INVALIDATED (the user sees the new result and confirms again)
   2. activation flag on? emergency stop off? origin == manual? connection healthy?
   3. idempotency: request_id is unique (journal row is written BEFORE the broker call)
   4. broker preflight: order_check (margin, retcode)
   5. order_send (the only call site in the codebase)
   6. interpret the retcode; on timeout or an unknown result, mark UNCERTAIN and reconcile
      (history_orders/deals by comment and magic number) before anything else; never retry blindly
   7. record the fill price, slippage, position ticket and the broker SL/TP as set
   ▼
Positions / journal / reconciliation (existing execution/ modules, extended)
```

Key decisions:

- **One Risk Engine.** `RiskInputs` gains `manual_order` (side, volume, stop-loss, take-profit).
  - When it is present, a manual setup replaces the strategy setup. It has the same structural checks: SL on the correct side, broker stop level, tick rounding, and TP against the policy's reward:risk.
  - The user's volume is checked against the engine's own verified maximum volume. The engine never sizes up.
  - Every other mandatory area is unchanged and shared.
  - This changes engine behaviour, so the engine version goes from 9 to 10, with review.
- **Approval is never permission.** `APPROVED_FOR_MANUAL_REVIEW` only enables the confirmation step. Submission requires a current confirmation, a fresh re-validation with the same fingerprint, and the activation flag.
- **Manual and autonomous are separate pathways.** The origin is set by the server from the route, never from the request body. The autonomy policy keeps refusing `origin=autonomous`. A manual order never needs autonomy to be on, and autonomy never removes per-order confirmation.
- **Single broker call site.** `order_send` and `order_check` exist only in `integrations/adapters/mt5_execution.py`. That module runs through the existing single MT5 runner (lock or worker), so requests are serialised.
- **Broker verification before activation.** Account and symbol specifications are re-read and compared with the recorded values at milestone D. A mismatch blocks activation.

## 2. Blocking messages (specific, never generic)

Each blocking finding maps to one sentence and one action. Examples:

| Finding | Message | What the user can do |
|---|---|---|
| per-trade risk over limit | Order blocked: your estimated risk exceeds the permitted limit (0.5% of equity). | Reduce the volume or move the stop-loss closer. |
| free margin | Order blocked: available margin is insufficient. | Reduce the volume. |
| spread | Order blocked: the current spread exceeds the permitted threshold. | Wait for the spread to narrow. |
| stale quote | Order blocked: market data is stale. Waiting for a fresh quote. | Wait; validation repeats automatically. |
| stop level or side | Order blocked: the stop-loss is invalid for this instrument. | Place the stop-loss on the other side of the price, at least the broker's minimum distance away. |
| connection | Order blocked: the account connection is unavailable. | Check MetaTrader 5. |
| daily | Order blocked: the daily loss limit has been reached. | No further orders today. |
| costs | Order blocked: Johanna cannot verify the required trading costs. | Requires approved cost evidence (administrator). |
| emergency stop | Order blocked: the emergency stop is active. | An administrator must clear it. |
| not activated | Order blocked: real-account order submission has not been activated. | Activation requires the owner's confirmation after the readiness review. |

All applicable reasons are shown together, and validation refreshes as inputs and quotes change (debounced).

## 3. Owner decisions needed

Until each is decided, every check that depends on it **blocks** the order:

| # | Decision | Why it matters |
|---|---|---|
| M-1 | Maximum drawdown or overall loss limit: threshold, reference point and reset rule (RE-1) | The brief requires a drawdown restriction; none exists |
| M-2 | Maximum spread per instrument (absolute, or a multiple of the typical spread) | The brief requires a spread limit |
| M-3 | Maximum accepted deviation (slippage) on market orders | Sets the `deviation` field and the slippage bound |
| M-4 | Is a take-profit mandatory for manual orders? (The policy's reward:risk is 1:2) | "Take-profit validity where required by the approved policy" |
| M-5 | Confirmation expiry (proposal: 15 seconds, or the next quote change, whichever comes first) | Binds the confirmation to current prices |
| M-6 | D14: confirm the account type is Standard Cent | Recorded as INDICATED_NOT_CONCLUSIVE |
| M-7 | Approve cost evidence (commission, slippage, holding assumption) once collected | Without it every order shows "cannot verify the required trading costs" |

## 4. Milestones

| Milestone | Deliverable | Who signs off |
|---|---|---|
| A | Engine v10 manual mode, services, API (RBAC: TRADER and above; CSRF), ticket UI, confirmation, idempotent submission, reconciliation, positions management, journal. Activation flag off | Claude reports; not accepted |
| B | Independent verification of the Risk Engine changes and broker preflight | Independent reviewer |
| C | MT5 execution adapter tested against a simulated broker: every retcode, timeout, partial fill, duplicate, restart mid-flight | Claude reports; reviewer checks |
| D | Read-only connection to the real account; identity confirmation (login and server shown to the owner only); specifications re-verified | Owner starts it; owner confirms identity |
| E | Readiness review: security, idempotency, reconciliation, failure handling | Independent reviewer |
| F | Owner confirms activation (audited flag) | Owner |
| G | Live manual use, with confirmation for every order | Owner |

## 5. Tests (acceptance §11)

Each line below becomes at least one automated test, using the simulated broker only:

- A blocked order cannot reach the broker: the spy adapter records zero `order_check` and `order_send` calls for every blocking reason, and for an inactive flag, an emergency stop, the autonomous origin, an expired token or a token from another user.
- A valid order requires its own confirmation. Validation alone never calls the adapter.
- Any change to volume, SL, TP, symbol, side, quote, spread, account state, policy or costs changes the fingerprint and invalidates the confirmation.
- The Risk Engine cannot be bypassed: the submit route rejects bodies that carry volume or prices that differ from the token, and the gateway re-evaluates on submit.
- Duplicate `request_id`, double-clicks and concurrent submits give exactly one broker call.
- A timeout or unknown retcode gives UNCERTAIN, then reconciliation, with no automatic resend. A restart during UNCERTAIN resumes reconciliation.
- Fills, slippage, tickets and the broker's SL/TP are journalled as the broker reports them. A missing SL after a fill gives an alert, never silence.
- Manual trading works with autonomy off. The scheduler stays locked. Autonomous orders are still refused.
- Close and modify act only on the ticket requested, are re-validated, and can never remove an existing stop-loss.
- Every failure state is visible, with an action.
- Existing guard tests that assert `order_send` appears nowhere will be **replaced, not deleted**, by stricter tests:
  - `order_send` and `order_check` appear only in `mt5_execution.py`;
  - that module is imported only by `ManualExecutionService`;
  - it is never called when the flag is off or the origin is not manual.

## 6. What this plan does not change

- No autonomous pathway.
- No scheduler activation.
- No change to the per-trade (0.5%) or daily (2%) limits.
- No cost is assumed.
- No live connection before D.
- No activation before F.
