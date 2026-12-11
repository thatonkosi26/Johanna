# Manual real-account trading: owner decision register

Status: **all decisions open** (2026-12-10). Since the Risk Engine programme (2026-12-10) the
owner enters M-1, M-2, M-3, M-5 and M-6 in the application: **Admin → Configuration → Manual
Order Risk Policy**. Every save is a new append-only version in `risk_policy.sqlite3` (beside
the workspace store; never `data/`, never the production journal), with the actor, a required
reason and a fingerprint, and it is recorded as `RISK_POLICY_SAVED` in the security audit (a
save whose audit record cannot be written is refused). Nothing is pre-filled. With no saved
version the policy is `ManualOrderPolicy()` (`src/johanna/risk/manual_order.py`), where every
field is `None`. An undecided value is reported as **UNVERIFIED** and blocks every manual order
(fail-closed). Claude has not chosen, suggested as a default or invented any value.

| ID | Decision | Policy field | Blocks (Risk Engine check) | Status |
|---|---|---|---|---|
| M-1 | Maximum daily and overall drawdown: thresholds, overall reference (fixed amount or high-water mark), reset | `daily_drawdown_pct`, `overall_drawdown_pct`, `overall_reference`, `overall_reference_amount` | `manual.drawdown`, `manual.daily_drawdown`, `manual.drawdown_reference`, `manual.daily_drawdown_reference` | Open. The daily reference is fixed by design: the trading day's starting balance (00:00 SAST), i.e. the verified balance less the realised P&L since 00:00 SAST. The high-water mark is kept across restarts. |
| M-2 | Maximum spread per instrument (EURUSDc, GBPUSDc, USDJPYc), in points | `max_spread_points` | `manual.spread` | Open |
| M-3 | Maximum accepted deviation (slippage) on market orders, in points | `max_deviation_points` | `manual.deviation` | Open |
| M-4 | Is a take-profit mandatory? | none: the v9 policy requires it and is unchanged | `construction.take_profit` when absent | Applied as the v9 rule. Changing it is a policy change. |
| M-5 | Confirmation expiry (seconds, at most 120) | `confirmation_ttl_seconds` | `manual.confirmation_expiry`; the confirmation book refuses to issue | Open |
| M-6 | D14: account type confirmed as Standard Cent (USC), plus the expected account profile (broker company, server, account type, currency) | `account_type_confirmed`, `expected_account` | `manual.account_type`, `manual.account_identity` | Open: no D14 confirmation exists, and none has been fabricated. The page can copy the connected account into the fields; the owner still reviews and saves it. |
| M-7 | Approve cost evidence (commission, slippage, holding assumption) | none: production `COST_TERMS` stays empty | existing v9 `costs` area | Open: no D15 evidence fabricated |

## Owner instructions recorded on 2026-12-10 (pre-copy review)

- M-1, M-2, M-3, M-5, M-6 and M-7 stay unresolved until their review and evidence requirements
  are met. M-4 keeps the existing v9 take-profit rule.
- Confirmation stays bound to the exact bid/ask. No price tolerance.
- No maximum holding-period rule. Unverified swap and cost evidence keep blocking the affected
  orders.
- Missing owner policy values keep blocking submission.
- No loosening of stop-loss protection. No pending orders.
- No real-account connectivity and no real order submission.
- **The real MT5 submission adapter is held back** pending the separate execution-path approval.
  Only the gateway contract and test simulators are proposed for copy-back.
- **Manual execution needs an explicit per-user permission.** An administrator grants or revokes
  it, with a reason. It defaults to absent, also for administrators, and is never granted by
  creating an account or changing its role. The Trader/Administrator roles are unchanged.
  Grants and revocations are records in the append-only, hash-chained security audit.
  The permission is checked at confirmation and on every submission. Each refusal and each
  submission is audited, and a submission whose audit record cannot be written is refused.

## Design decisions taken in the Risk Engine programme (2026-12-10), for owner review

These are implementation choices, not policy values. Each needs the owner's acceptance and an
independent review (RD-13). None has been marked as reviewed.

| ID | Choice | Where |
|---|---|---|
| R-1 | An UNCERTAIN order is never resent and never auto-resolved. The owner can resolve it as "not executed" only with a written reason of at least 10 characters, and only after a fresh broker lookup returns not found. If the broker finds it, it is recorded as filled instead. | `BrokerGateway.resolve_not_executed`, Admin → Orders & Reconciliation |
| R-2 | Event risk fails closed: a manual order inside a high-impact calendar event window fails; an unreadable calendar makes the check unverified (blocks). | `risk_engine._manual_event_risk`, `WorkspaceAPI.event_risk` |
| R-3 | The daily guardrails (daily and weekly loss, daily profit target, trades per day, trading window, consecutive losses) are **separate** from M-1. Guardrails use realised, broker-verified results only and can only restrict. M-1 uses worst-case equity (equity less the new order's loss, open-position risk and pending-order risk). An empty guardrail is "not set: not applied". | `risk/guardrails.py`, `risk_engine._manual_guardrails`, `_manual_drawdown` |
| R-4 | Position modify/close goes only through the gateway (`BrokerGateway.change_position`), with permission, fresh position-rule checks against a fresh position read (corrected 2026-12-10: there is no Risk Engine re-check on this path; a change may only tighten or close, so it cannot add risk), an audit record written before the action, idempotency and reconciliation. Production has no adapter, so these actions stay unavailable. A stop-loss may never be removed or loosened. | `execution/broker_gateway.py`, `execution/position_rules.py` |
| R-5 | Lifecycle status model (13 statuses) with enforced ledger transitions; an unreadable ledger counts as one unresolved order and blocks new orders. | `execution/lifecycle.py`, `execution/manual_orders.py` |
| R-6 | TradingView chart (display only): Johanna's main Content-Security-Policy gains `frame-src http://127.0.0.1:* http://localhost:*`, so it can frame its own `/chart-frame` page under the other loopback host name. `script-src 'self'` is unchanged. The frame page has its own narrow CSP. `/chart-frame` is a new PUBLIC route (data-free; the other host name has no session cookie), so the public-route guard in `tests/test_auth_security.py` was updated to list it. Hardened 2026-12-10: the main CSP now names the **exact** other-loopback origin on the same port (`frame-src http://localhost:<port>` when served from 127.0.0.1, and the reverse); any other host gets `frame-src 'none'` (`chart_frame.frame_origin`, `api._csp`). Second hardening 2026-12-10 (R-6 review evidence, `docs/reviews/2026-12-10_R6_TRADINGVIEW_SECURITY_REVIEW.md`): the iframe sandbox no longer allows popups (a popup would escape the sandbox at the frame's origin), the attribution link moved to Johanna's caption, and the frame is refused unless loaded as an iframe (`Sec-Fetch-Dest`; plus a framed-only check in the frame script). This is a security change for review; not independently reviewed. | `backend/api.py` `_csp`, `backend/chart_frame.py`, `docs/TRADINGVIEW_CHART_INTEGRATION.md` |
| R-8 | Confirmation price tolerance (2026-12-10, remediation programme). A confirmation stays bound to the order identity (account, broker symbol, order type, direction, status, sized volume, rule versions); any identity change refuses it. The entry price may move by at most M-3 `max_deviation_points` (rounded points) between confirmation and submission; with M-3 unset the full fingerprint must match exactly, as before. Submission still runs a fresh Risk Engine approval. Not independently reviewed. | `execution/manual_orders.py` (`order_identity`, `_price_ok`), `backend/manual_trading.py` |
| R-9 | Suggested defaults (owner request 2026-12-10: "use default values which I can then change/edit later"). The Manual Order Risk Policy page has a "Fill in suggested defaults" button. It fills only EMPTY fields: M-1 daily 3 %, overall 10 % from the high-water mark; M-2 spread 20 / 25 / 25 points (EURUSDc / GBPUSDc / USDJPYc); M-3 deviation 10 points; M-5 expiry 60 s. Nothing is saved until the owner presses Save, which creates an audited version, and every value stays editable. The store still starts empty (`test_nothing_is_prefilled_and_every_decision_starts_open`). M-6 (D14 account confirmation) and M-7 (D15 cost evidence) are never suggested. With M-7 open, no proposal carries a volume. | `web/admin/risk_policy.js` (`SUGGESTED_DEFAULTS`) |
| R-7 | The MT5 history import (read-only `history_deals_get` on the existing worker) is built and enabled on demand ("Import from MT5"), per the owner's earlier read-only decision. Nothing in development or tests connects to a real account. | `execution/broker_history.py` |
| R-10 | Owner setup gate (owner request 2026-12-10: "at signin, if these are not set, let the admin force-set these before accessing the rest of the platform, if they are then no need for this step"; scope chosen: M-1 to M-7, all of them). After sign-in, an administrator is held on Owner Decisions, Manual order policy and Costs & Evidence (sign-out and the emergency stop stay available) until the backend reports the policy has no open decision (M-1, M-2, M-3, M-5, M-6) and the cost registry holds a currently APPROVED commission record and slippage record (M-7). Complete = no step. An expired, rejected or withdrawn approval closes the gate again at the next navigation. An unreadable source counts as not complete (fail closed). M-6 needs MT5 connected, so without MT5 the gate cannot be completed (accepted by the owner). Traders are never held. The gate sets and approves nothing and relaxes no check; the Risk Engine refuses manual orders while any decision is open, gate or not. It is a navigation gate: the backend still enforces permissions per endpoint as before. Config `auth.require_owner_setup` (default true; the browser test harness turns it off except in the gate tests). Not independently reviewed. | `backend/owner_setup.py`, `GET /api/workspace/setup/status` (admin), `web/shared/setup_gate.js`, `web/app.js` (`enterGatedWorkspace`); tests `test_owner_setup.py`, `test_browser_owner_setup.py`, `test_workspace_features.py::test_setup_status_is_administrator_only_and_reports_m1_to_m7` |
| R-11 | Saved risk preferences override the built-in Risk Engine policy (owner 2026-12-10: "my preferences should override the backend defaults"; scope answer: **full override**, looser values included). Risk per trade and its capital reference (balance or equity), minimum reward:risk, maximum open positions, and the optional daily risk, currency exposure, correlated-group risk and correlation limits replace the built-in `RiskPolicy` values in live evaluation through `risk_engine.current_policy()` (installed by the running application; removed on stop). The Risk Engine's hard bounds still apply (for example at most 5% per trade, 10% daily); a combination it cannot use is refused at save time with the reason. A saved version that no longer validates makes live evaluation fail closed. The strategy coordinator and the opportunity filter use the same live minimum reward:risk (the engine recomputes the coordination with its own policy, so both agree). Research and replay keep the built-in policy. Built-in policy records are unchanged (`risk_capital` is recorded only when it is balance). Timeframe and trade-management preferences, the maximum aggregate open risk and the operating mode stay stored-only; execution stays disabled. Not independently reviewed. | `risk/risk_engine.py` (`current_policy`, `set_policy_provider`, `policy_record`, `risk_capital`), `persistence/trading_config.py` (`effective_policy`), `backend/application.py` (`live_risk_policy`); tests `test_risk_policy_override.py`, `test_trading_config.py` |
| R-12 | In-app switches for news, the economic calendar and the AI assistant (owner 2026-12-10). Administrator only, audited before the write, saved beside the account store (never in `data/`). They override `johanna.toml` and apply at the next start (the services are built at start-up); the Settings panel shows what runs now and what the next start uses. Switching the calendar on is the owner's authorisation for the existing provider and uses `collectors.calendar.toml`; switching news on with no sources uses the four authorised sources. Execution is never a switch. | `backend/integration_settings.py`, `GET/POST /api/workspace/settings/integrations`, `web/admin/integrations.js`; tests `test_integration_settings.py`, `test_browser_integrations.py` |
| R-13 | Setup defaults (owner 2026-12-10: "there should be default values already set, the process of setting up is tedious"). The setup step offers "Use suggested settings": after a review dialog, every EMPTY policy value gets its suggested starting value (R-9 values) and, if ticked, the account is confirmed from the connected MT5 account (M-6); saved as one audited, editable version. Values the owner set are never changed. Commission and slippage (M-7) are not recorded or approved for the owner: they stay the owner's own exact-value approval. | `backend/owner_setup.py` (`suggested_policy`), `POST /api/workspace/setup/suggested`, `web/shared/setup_gate.js`; tests `test_owner_setup.py`, `test_browser_owner_setup.py` |
| R-14 | Shadow evaluation activation (owner 2026-12-11, answering "Unlock it?": "Yes, unlock it", overriding the standing "do not activate schedulers" rule for shadow evaluation only). The RD-12 lock stays the code default; `[shadow] activation_authorised = true` in the owner's TOML (TOML only, no environment variable) lifts it, and an administrator then switches the scheduler on or off on Shadow Research (audited). The scheduler never starts by itself. Paper scoring only: execution stays disabled and no order path is touched. Not independently reviewed. | `infrastructure/config.py` (`ShadowConfig`), `backend/application.py`, `web/admin/shadow.js`; tests `test_shadow_owner_activation.py`, `test_browser_shadow_owner_switch.py` |

## Remaining design questions for Milestones B and E (not policy values)

1. Granting the permission: there is an administrator API but no administrator screen control
   yet. Should a grant expire, or require re-authentication?
2. The ledger location (`manual_orders.sqlite3` beside the store) and its link to the journal:
   needs schema approval before F.
3. The close/modify path through the gateway is now built (R-4) and tested only against a
   simulated broker. The real adapter's `modify_protection`/`close_position` stay held back.
4. Account login identity check: deferred to Milestone D. The gateway refuses until it is confirmed.
5. UNCERTAIN orders are never auto-resolved to NOT_SENT. Resolution is by reconciliation or a manual
   owner review.
6. The real MT5 adapter (held back): its review belongs to the separate execution-path approval,
   and to Milestone C with simulated broker responses.

## Recording a decision

Record the owner's decision, its date and its wording in this file. Then make the code change in
`ManualOrderPolicy`, with a test, and have it independently reviewed (RD-13). A decision does not
activate submission: that remains Milestone F.
