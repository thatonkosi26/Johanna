# Independent review package: Milestones B and E (2026-12-10)

**Status: NOT REVIEWED.** This package was prepared by Claude, the author of the changes. Under
RD-13, Claude cannot review its own security or contract changes, and has not recorded any
reviewer, verdict or acceptance. The reviewer fills in section 5.

## 1. Scope

| Milestone | Subject | Main files |
|---|---|---|
| B | Risk Engine for manual orders: required checks, sizing never increased, drawdown (worst case), account identity, guardrails, event risk, owner policy versions | `src/johanna/risk/risk_engine.py`, `src/johanna/risk/manual_order.py`, `src/johanna/persistence/risk_policy_store.py`, `src/johanna/backend/risk_policy_service.py`, `src/johanna/backend/risk_service.py`, `src/johanna/risk/guardrails.py`, `src/johanna/backend/guardrails_service.py` |
| E | Gateway lifecycle: status model, ledger transitions, idempotency, no resend, reconciliation, UNCERTAIN resolution, position modify/close through the gateway only | `src/johanna/execution/lifecycle.py`, `src/johanna/execution/manual_orders.py`, `src/johanna/execution/broker_gateway.py`, `src/johanna/execution/position_rules.py`, `src/johanna/backend/manual_trading.py` |
| Security (related) | Content-Security-Policy change for the TradingView chart frame | `src/johanna/backend/api.py` (`_CSP`), `src/johanna/backend/chart_frame.py`, `docs/TRADINGVIEW_CHART_INTEGRATION.md` §6 |

## 2. Properties to verify

1. No production path reaches `order_send` or any adapter mutation. The production gateway has
   no adapter and `activated=False` (`test_execution_boundary.py`).
2. Volume is never increased. A lower permitted maximum is offered only as an explicit,
   re-validated choice.
3. Every required manual check that is missing or unverified yields `UNVERIFIED`, and no
   confirmation is issued.
4. The confirmation is single-use and bound to the order identity, account and user. It expires
   per M-5. Changed 2026-12-10 (R-8): the entry price may move by at most M-3
   `max_deviation_points`; with M-3 unset the exact bid/ask must still match. Any identity
   change (account, sized volume, rule versions) refuses it, and a fresh Risk Engine approval is
   still required at submission.
5. Submission re-validates, checks the permission and writes the audit record first. An audit
   failure refuses the submission.
6. Ledger transitions follow `LEDGER_TRANSITIONS` only. Events cannot be updated or deleted.
   Orders cannot be deleted.
7. A timeout after send results in UNCERTAIN, and the order is never resent. Any unresolved
   order blocks new orders and position actions. The one exception is the order's own request:
   `BrokerGateway.blockers(exclude_request=...)` does not count it, so a repeated or concurrent
   submission of the same request reaches the ledger's idempotency check and is answered
   DUPLICATE, never resent and never reported as NOT_SENT
   (`test_manual_execution.py::test_concurrent_submissions_of_one_request_send_once`).
   The ledger shares one sqlite connection between threads. Every read now holds the
   ledger's reentrant lock, as writes already did. Before this, a read during a write could
   raise `sqlite3.InterfaceError`, and the unresolved-order check then failed closed with
   NOT_SENT. Under CPU load this happened in 27 to 243 of 300 runs; with the lock it happened
   in 0 of 300. See `ManualOrderLedger._lock` and `_serialised` in
   `execution/manual_orders.py`, and
   `test_execution_lifecycle.py::test_ledger_reads_during_writes_never_misuse_the_shared_connection`,
   which fails 5 of 5 times without the lock.
8. Resolving UNCERTAIN as not executed requires an administrator, a reason of at least 10
   characters, an audit record and a fresh "not found" lookup.
9. A stop-loss can never be removed or loosened. Closing a position needs the M-3 deviation.
10. Drawdown uses worst-case equity, including open-position and pending-order risk. The daily
    reference survives a restart, and so does the high-water mark.
11. Guardrails can only restrict. An evaluation failure is unverified, never clear.
    `guardrails=None` leaves the final decision byte-identical.
12. The policy store is append-only, needs a reason, and audits every save. An invalid or
    unreadable policy means every decision is open.
13. Chart frame: no third-party script runs in Johanna's origin. The frame has
    `connect-src 'none'` and `frame-ancestors` limited to the exact parent. The main CSP gains only
    loopback `frame-src`.

## 3. Evidence

- Tests: listed in `docs/RISK_ENGINE_ARCHITECTURE.md` §9. The final regression numbers are in
  the final report.
- Simulated brokers exist **only in tests**: `SimBroker` (`test_manual_execution.py`) and
  `PositionBroker` (`test_execution_lifecycle.py`).
- Open owner decisions are in `docs/plans/2026-12-09_MANUAL_TRADING_DECISION_REGISTER.md`
  (M-1 … M-7, R-1 … R-7).

## 4. Known limitations

- The real MT5 adapter (submission, modify, close) is held back and not part of this package.
- The account login identity is checked by profile (company, server, type, currency), not by
  login number (Milestone D).
- Event risk depends on the economic calendar adapter's coverage.
- Production resolution of UNCERTAIN orders is impossible without an adapter, by design.

## 5. Reviewer record (to be completed by the reviewer)

| Item | Reviewer | Date | Verdict | Notes |
|---|---|---|---|---|
| Milestone B | | | | |
| Milestone E | | | | |
| CSP change (R-6) | | | | |
