# Independent review package: final verification (2026-12-10)

**Status: NOT REVIEWED.** Claude prepared this package and also wrote the changes it covers.
Under RD-13, Claude cannot review its own security or contract changes. No reviewer, verdict or
acceptance is recorded here. The reviewer completes section 8.

This package extends `2026-12-10_INDEPENDENT_REVIEW_PACKAGE_B_E.md`, which lists properties
1–13 for Milestones B and E. It does not replace it. Where the two differ, this package is newer.

Execution stays disabled throughout. The production gateway has no adapter and
`activated=False`. No test connects to MT5 or Exness. Simulated brokers (`SimBroker`,
`PositionBroker`) exist only in tests. The production `COST_TERMS` are unchanged and empty, so
every proposal is unverified on costs and carries no volume. Unknown costs are never treated as
zero.

## 1. Scope

| Area | Main files | Decision |
|---|---|---|
| A. Risk Engine v10 manual-order pathway | `risk/risk_engine.py`, `risk/manual_order.py`, `backend/manual_trading.py` | M-1 … M-7 (owner policy) |
| B. v9 compatibility of the strategy path | `risk/risk_engine.py` | Constraint: the 545 v9 strategy trade plans stay identical |
| C. Concurrent order protection | `execution/manual_orders.py` (`ManualOrderLedger._lock`, `_serialised`), `execution/broker_gateway.py` (`blockers(exclude_request=…)`, `unresolved_count`) | R-5 |
| D. Confirmation lifecycle and R-8 | `execution/manual_orders.py` (`ConfirmationBook`, `order_identity`, `_price_ok`), `backend/manual_trading.py` (`submit`) | R-8 (new) |
| E. Permissions and administrator order visibility | `backend/manual_trading.py` (`_require_permission`, `order_status`, `orders`) | — |
| F. Uncertain submission and reconciliation | `execution/broker_gateway.py` (`submit`, `reconcile`, `resolve`) | R-1 |
| G. TradingView frame security (R-6) | `backend/api.py` (`_csp`, `_chart_frame`), `backend/chart_frame.py` (`frame_origin`, `check_destination`), `web/shared/tv_chart.js`, `web/chart/frame.js` | R-6; full evidence in `2026-12-10_R6_TRADINGVIEW_SECURITY_REVIEW.md` |
| H. M-7 trading-cost evidence and approval | `backend/cost_operator.py`, `backend/workspace_api.py` (routes), `backend/auth/permissions.py`, `web/admin/cost_registry.js` | M-7 / D15 |
| I. Policy review before save (M-1 … M-6) | `web/admin/risk_policy.js` (`reviewMarkup`), `backend/risk_policy_service.py` (unchanged validation) | M-1 … M-6 |
| J. Calendar refresh restart and journal audit | `backend/data_services.py` (`retry_refresh`), `backend/workspace_api.py` (`_calendar_refresh`), `backend/trader_journal.py` (`_audit`) | — |

## 2. Properties to verify

### A. Manual-order pathway

- **A1.** The Risk Engine approves a manual order only when every required check passes:
  - the policy decisions M-1 … M-6;
  - spread, stop distance, per-trade and daily risk;
  - margin, worst-case drawdown, account identity, guardrails and event risk.

  Anything missing gives `UNVERIFIED`, and then no confirmation is issued.
- **A2.** Volume is never increased. A lower permitted maximum is only offered as an explicit
  choice, which is validated again.
- **A3.** Submission order:
  1. Check the permission.
  2. Re-evaluate the Risk Engine on fresh market and account data (`_evaluate(..., fresh=True)`).
  3. Consume the confirmation.
  4. Write the audit record (required: an audit failure refuses the submission).
  5. Issue the authorisation.
  6. Call the gateway.

  The broker order uses the **fresh** proposal's entry price (`_broker_order`).

### B. v9 compatibility

- **B1.** Every strategy-path `plan_trade` / `finalise` call made during the test run is
  replayed through the v9 reference engine with the same inputs and calculator answers. The
  results must be JSON-identical. Manual-order calls (v10 only) are excluded and counted
  separately. See section 6 for the result.

### C. Concurrent order protection

- **C1.** All reads and writes of the shared sqlite connection hold the ledger's re-entrant
  lock. Before this fix, a read during a write raised `sqlite3.InterfaceError`, and the
  unresolved check then failed closed as NOT_SENT.
- **C2.** An order's own ledger record never blocks it (`exclude_request`). A repeated or
  simultaneous submission of the same request therefore reaches the ledger's idempotency check
  and is answered DUPLICATE. It is never resent.
- **C3.** Self-exclusion covers only the order's own request. While any other order is
  unresolved, every new request is refused before the ledger: nothing is written and nothing is
  sent.

### D. Confirmation lifecycle and R-8

- **D1.** A confirmation is bound to the user and to the order identity:
  - account (profile: company, server, type, currency);
  - broker symbol and the exact order;
  - direction and the Risk Engine verdict;
  - sized volume and rule versions.

  Any change refuses it.
- **D2.** The entry price may move by at most M-3 `max_deviation_points`, compared in rounded
  whole points.
- **D3.** If M-3 is not set, the full fingerprint, including exact prices, must match.
  - In that state the service cannot send anything: `_broker_order` returns None without a
    deviation, so the outcome is NOT_SENT. Today the Risk Engine does not approve with M-3 open.
  - The exact-match rule is a second, independent guarantee.
- **D4.** `consume` removes the confirmation before any check. A refused, expired, foreign or
  used confirmation can therefore never be used again, and `peek` no longer finds it.
- **D5.** A confirmation expires per M-5, and an expired one is purged.

### E. Permissions and visibility

- **E1.** The manual-execution permission is checked on every confirm, submit and position
  action (`_require_permission`), and each refusal is audited. Validate is a read-only Risk
  Engine evaluation: it issues no confirmation and sends nothing, so it does not check the
  permission.
- **E2.** Order visibility:
  - A trader reads only their own orders. Another user's order answers 404, so its existence is
    not revealed.
  - An administrator reads every order's status and the full list, for oversight and
    reconciliation (changed 2026-12-10).
  - `user_id` and `fingerprint` are never returned.
- **E3.** Resolving an UNCERTAIN order as "not executed" requires all of:
  - an administrator;
  - a reason of at least 10 characters;
  - an audit record;
  - a fresh broker lookup that returns "not found".

### F. Uncertain submission and reconciliation

- **F1.** A timeout or unrecognised answer after `send` becomes UNCERTAIN, and the order is
  never resent.
- **F2.** Reconciliation reads the broker and records what it finds. It never sends.
- **F3.** A restart resolves interrupted orders by reconciliation, without resending.

### G. R-6 TradingView frame

- **G1.** No third-party script runs in Johanna's origin. The chart is a sandboxed iframe served
  by Johanna at `/chart-frame` under the *other* loopback host name, which is a different
  origin.
- **G2.** The main CSP's `frame-src` names only the exact other-loopback origin on the same port.
  Any other host gets `frame-src 'none'`. This was hardened on 2026-12-10; the earlier policy
  was `http://127.0.0.1:* http://localhost:*`. `script-src 'self'` is unchanged.
- **G3.** The frame page has its own CSP:
  - `connect-src 'none'`;
  - `frame-ancestors` limited to the exact parent.
- **G4.** The sandbox is exactly `allow-scripts allow-same-origin`. Popups were removed on
  2026-12-10 (finding R6-F1: a popup would escape the sandbox at the frame's origin). There is no
  `allow-forms`, `allow-top-navigation`, `allow-modals` or `allow-downloads`, and the frame has
  `referrerpolicy="no-referrer"`. The attribution link is in Johanna's caption.
- **G6.** The frame is never loaded top-level (finding R6-F2). The server refuses
  `Sec-Fetch-Dest` other than `iframe`, and the frame script refuses to load the widget when
  not framed.
- **G7.** Messages: the parent accepts only its own frame's window at the chart origin, and only
  the state words loading, ready or failed. Forged messages carrying prices, volumes or orders
  change nothing and start no request.
- **G5.** Data separation:
  - The chart is display-only, and nothing reads a price from it.
  - The Risk Engine, sizing and strategies use MT5 and Johanna's pipeline only.
  - Owner decision 2026-12-10: the administrator side shows no TradingView chart; traders see
    it on the Trading page only.

### H. M-7 trading-cost evidence and approval

- **H1.** Administrator only: traders get 403 on every cost-evidence route.
- **H2.** Recording is never approval. A record is RECORDED, and nothing reaches the
  `ProductionCostGate` until it is APPROVED.
- **H3.** The evidence class (broker document, raw observation, documented claim, assumption),
  source, and evidence date travel with the record. A future date and a source shorter than 10
  characters are refused. Assumptions and claims are stored PROVISIONAL.
- **H4.** Approval requires all of:
  - the provenance acknowledgement;
  - a reason of at least 10 characters;
  - the exact converted value typed back;
  - live broker terms for every covered instrument.

  Anything missing is refused, and the refusal is not recorded as a decision.
- **H5.** An approval expires 30 days after it is made and is renewed only by a new APPROVED
  decision. Rejected and invalidated records cannot be decided again (journal trigger, answered
  409).
- **H6.** Every record and decision **request** is written to the required security audit
  *before* the registry write, and the outcome is written afterwards. If the audit cannot be
  written, the answer is 503 and nothing is recorded or approved. Defect found and fixed during
  this verification: the audit used to follow the registry write, so an approval could take
  effect unaudited when the audit failed.
- **H7.** The page states the evidence held without upgrading it. The commission is a documented
  claim and the 1.5-pip slippage is an assumption. Capture dates are the originals.

### I. Policy review before save

- **I1.** Nothing is saved by filling the form or by "Fill in suggested defaults". Saving opens a
  review that lists every change (now → after saving), the decisions still open and what an open
  decision blocks. Only "Save this version" sends the request, and the backend validates it.
- **I2.** Each setting states its purpose, units, the effect of leaving it empty and the
  evidence held. M-6 shows the owner's Standard Cent statement as a statement, not a
  confirmation.
- **I3.** Fail-closed behaviour is unchanged. An empty M-1 … M-6 keeps its check UNVERIFIED and
  the Risk Engine approves no manual order.

### J. Calendar refresh and journal audit

- **J1.** Restarting calendar refresh is administrator-only and audited. It never fetches from
  the provider directly (the facade's minimum fetch interval of at least one hour applies). A
  disabled or unconfigured calendar is reported and left unchanged, and a running refresher is
  left alone.
- **J2.** The News page never shows "no calendar data" as "no events". Event risk is then UNKNOWN.
- **J3.** Every trader journal annotation save and screenshot add or delete is in the append-only
  security audit (trade, changed field names, time). Note text and image data are never copied
  into it.
- **J4.** Manual and automated results: automated is zero by construction (the ledger accepts
  only origin `manual`). It is stated as such, never estimated.

## 3. Evidence: tests per property

| Property | Tests |
|---|---|
| A1–A3 | `test_risk_manual_order.py`; `test_manual_execution.py::test_blocked_orders_cannot_be_confirmed_or_reach_the_broker`, `::test_a_confirmed_order_is_sent_once_and_recorded_as_the_broker_reports`, `::test_the_permitted_maximum_is_shown_and_must_itself_be_confirmed` |
| B1 | Differential run (section 6) |
| C1 | `test_execution_lifecycle.py::test_ledger_reads_during_writes_never_misuse_the_shared_connection` (5 of 5 consecutive runs passed on 2026-12-10) |
| C2 | `test_manual_execution.py::test_concurrent_submissions_of_one_request_send_once` |
| C2, C3 | `test_manual_execution.py::test_simultaneous_requests_while_an_order_is_uncertain` (new; 5 of 5 consecutive runs passed): 4 simultaneous repeats of the uncertain request give DUPLICATE, and 6 simultaneous new requests give NOT_SENT / UNRESOLVED_ORDERS. One send, nothing written. |
| D1 | `::test_identity_changes_invalidate_even_within_the_price_tolerance[sized_volume, risk_rule_versions, direction]` (new), `::test_an_account_change_invalidates_the_confirmation`, `::test_a_lost_approval_invalidates_the_confirmation` |
| D2 | `::test_the_price_deviation_is_bounded_by_the_policy[10 / -10 accepted, 11 refused]` (new), `::test_a_price_move_within_the_accepted_deviation_is_sent_at_the_fresh_price`, `::test_a_price_move_beyond_the_accepted_deviation_invalidates` |
| D3 | `::test_without_a_decided_deviation_any_price_move_invalidates` |
| D4 | `::test_a_confirmation_cannot_be_used_twice`, `::test_an_invalidated_confirmation_cannot_be_reused` (new), `::test_an_expired_confirmation_cannot_be_reused` (new), `::test_another_users_confirmation_is_refused` |
| D5 | `::test_an_expired_confirmation_is_refused` |
| A3 (fresh price) | `::test_a_price_move_within_the_accepted_deviation_is_sent_at_the_fresh_price` (the broker receives the fresh ask) |
| E1 | `test_manual_execution_permission.py` |
| E2 | `test_manual_execution.py::test_order_visibility_owner_and_administrator_only` (new) |
| E3, F1–F3 | `test_manual_execution.py::test_a_timeout_is_reconciled_and_never_resent`, `::test_an_unrecognised_answer_is_reconciled`, `::test_a_restart_resolves_interrupted_orders_without_resending`; `test_execution_lifecycle.py` |
| G1–G4 | `test_chart_frame.py` (including `::test_main_policy_frames_only_its_own_chart_origin`, `::test_the_served_page_carries_the_exact_frame_origin`); `test_browser_trading_workspace.py` |
| G5 | `test_browser_trading_workspace.py::test_administrator_pages_show_one_chart_the_mt5_chart` |
| G4, G6, G7 | `test_chart_frame.py::test_sandbox_never_allows_forms_or_top_navigation` (tightened), `::test_frame_is_refused_unless_the_browser_loads_it_as_an_iframe` (5 cases), `::test_frame_script_refuses_to_run_the_widget_when_not_framed`; `test_browser_trading_workspace.py::test_chart_messages_cannot_influence_data_risk_sizing_or_orders` |
| H1–H6 | `test_cost_operator.py` (11 tests, including `::test_nothing_is_recorded_or_approved_when_the_audit_cannot_be_written`); `test_route_permission_crosscheck.py`; `test_auth_security.py` |
| H2, H4, H7 | `test_browser_cost_registry.py` (2 tests: evidence listed with classes and original dates; record, then refused without the acknowledgement, refused with a wrong value, approved with the exact value, expiry shown) |
| I1–I3 | `test_browser_trading_workspace.py::test_owner_sets_the_risk_policy_as_an_audited_version` (review shown, nothing saved before "Save this version"), `::test_suggested_defaults_fill_empty_fields_and_save_only_on_request`, `::test_each_policy_setting_explains_purpose_units_consequence_and_evidence`; `test_risk_policy*.py` (fail closed) |
| J1 | `test_calendar_refresh.py` (3 tests), `test_workspace_features.py::test_only_an_administrator_restarts_calendar_refresh_and_it_is_audited`, `::test_news_reports_how_the_calendar_is_kept_up_to_date` |
| J2 | `test_browser_trader_pages.py::test_trader_pages_use_plain_language_and_honest_states`, `::test_administrator_news_shows_restart_only_when_refresh_has_stopped` |
| J3, J4 | `test_trader_journal.py::test_journal_writes_are_audited_without_copying_the_note`, `::test_results_separate_manual_and_automated_trades_honestly` |
| Owner decisions page | `test_browser_owner_decisions.py` (statuses come from the backend; M15 shows option A) |

"New" tests were added during final verification. They add checks and change no product code.

## 4. Changes since the B/E package

- **R-8:** price tolerance bounded by M-3. The identity fields are listed in D1.
- **Ledger:** concurrency lock (C1) and self-exclusion (C2).
- **Order visibility:** administrators can read every order (E2).
- **R-6:** hardened to the exact origin (G2); then popups removed and top-level loading refused
  (G4, G6: findings R6-F1 and R6-F2).
- **M-7 operator tool** (H), **policy review before save** (I), **calendar refresh restart and
  journal audit** (J), and the **Owner Decisions** page.
- **Owner setup gate (R-10):** administrators are held on the setup pages until M-1 to M-7
  are settled; status from `GET /api/workspace/setup/status`, fail closed; traders are never
  held. Navigation only: no permission or Risk Engine rule changes.
- **TradingView attribution:** one working caption link; the dead in-frame copy is removed.
- **R-4 documentation corrected:** position modify/close gets fresh position-rule checks
  against a fresh position read, not a Risk Engine re-check. A change can only tighten or
  close.

## 5. Known limitations

- The owner setup gate (R-10) is a browser navigation step. An administrator who calls the API
  directly is not held; every endpoint keeps its own permission check, and the Risk Engine
  still refuses manual orders while any decision is open.
- The real MT5 adapter (submit, modify, close) is held back and not part of this package.
- The account identity is checked by profile, not by login number (Milestone D).
- Event risk depends on the economic calendar adapter's coverage.
- Production `COST_TERMS` are empty: no proposal carries a volume until the owner approves
  costs.
- The confirmation book is in memory, so confirmations do not survive a restart. This is by
  design: the trader confirms again.

## 6. Verification results

Filled in from the final runs. See the final verification report.

## 7. Open owner decisions

See `docs/plans/2026-12-09_MANUAL_TRADING_DECISION_REGISTER.md` and the final report.

## 8. Reviewer record (to be completed by the reviewer)

| Item | Reviewer | Date | Verdict | Notes |
|---|---|---|---|---|
| A. Manual-order pathway (v10) | | | | |
| K. Owner setup gate (R-10) | | | | |
| B. v9 compatibility | | | | |
| C. Concurrent order protection | | | | |
| D. Confirmation lifecycle and R-8 | | | | |
| E. Permissions and visibility | | | | |
| F. Uncertain submission and reconciliation | | | | |
| G. R-6 TradingView frame | | | | |
| H. M-7 evidence and approval | | | | |
| I. Policy review before save | | | | |
| J. Calendar restart and journal audit | | | | |
