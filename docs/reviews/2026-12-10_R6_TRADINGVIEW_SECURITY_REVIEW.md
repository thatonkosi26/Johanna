# R-6 TradingView chart: security review evidence

Date: 2026-12-10 · Prepared by: the implementer (Claude Code), **not** an independent reviewer.
Status: **evidence complete, independent review not done.** Nothing here marks R-6 as reviewed
(RD-13). The reviewer table at the end is empty on purpose.

## 1. Scope

The display-only TradingView Advanced Chart on the trader's Trading page, and everything that
lets it run:

| Part | File |
|---|---|
| Frame page, frame CSP, allowlists, origin and destination checks | `src/johanna/backend/chart_frame.py` |
| Route, main CSP `frame-src` | `src/johanna/backend/api.py` (`_csp`, `_chart_frame`) |
| Frame script (runs inside the frame) | `src/johanna/web/chart/frame.js` |
| Parent component (sandbox, messages, lifecycle) | `src/johanna/web/shared/tv_chart.js` |
| Only consumer | `src/johanna/web/trader/order_ticket.js` (mount, symbol, timeframe) |
| Permission | `/chart-frame` is `PUBLIC` (data-free); the API stays protected |

Administrator pages have no TradingView chart (owner decision 2026-12-10; tested).

## 2. Threat model

TradingView's script is **third-party code**. The design assumes it may misbehave and must not
be able to:

1. read Johanna's page, storage, cookies or session;
2. call Johanna's API, including the order endpoints;
3. feed a value into market data, the Risk Engine, sizing or execution;
4. navigate or replace Johanna's page, open forms or download files;
5. run outside its sandbox.

## 3. Properties and evidence

| # | Property | How it is enforced | Evidence (test) |
|---|---|---|---|
| P1 | The widget never runs in Johanna's origin | Frame served under the *other* loopback name, same port; refused under the embedding host | `test_chart_frame.py::test_frame_is_never_served_under_the_app_host_that_embeds_it`, `test_browser_trading_workspace.py::test_chart_is_one_isolated_frame_beside_the_ticket` |
| P2 | Johanna frames exactly one origin | Main CSP `frame-src` = the exact other-loopback origin on the same port; otherwise `'none'`; `script-src 'self'` unchanged; no `tradingview` in Johanna's CSP | `test_main_policy_frames_only_its_own_chart_origin`, `test_the_served_page_carries_the_exact_frame_origin` |
| P3 | The frame can make no request and is framed only by Johanna | Frame CSP: `default-src 'none'`, `connect-src 'none'`, `form-action 'none'`, `base-uri 'none'`, scripts only self + `s3.tradingview.com`, frames only the two widget hosts, `frame-ancestors` = the validated parent origin; `Referrer-Policy: no-referrer`; `nosniff` | `test_frame_is_served_with_its_own_narrow_policy` |
| P4 | Only allowlisted input reaches the page | Symbol and timeframe allowlists; `parent` must fully match `http://(127.0.0.1\|localhost):port` and be the other host name; JSON escaped inside `<script type="application/json">`; no inline executable script | `test_frame_refuses_anything_outside_the_allowlist`, `test_frame_configuration_uses_reference_symbols_and_documented_options` |
| P5 | The page is data-free; the API stays closed on the frame origin | No user, account or market data in the page; `/api/...` on the other host name answers 401/403 | `test_frame_page_is_public_but_data_free` |
| P6 | Sandbox without escape routes | `sandbox="allow-scripts allow-same-origin"` only: **no popups** (fixed in this review), no forms, no top navigation, no modals, no downloads; `allow=""`; `referrerpolicy="no-referrer"` | `test_sandbox_never_allows_forms_or_top_navigation` (tightened), `test_chart_messages_cannot_influence_data_risk_sizing_or_orders` |
| P7 | Never loaded top-level | Server refuses any `Sec-Fetch-Dest` other than `iframe` (fixed in this review); the frame script refuses to load the widget when `window.top === window.self` | `test_frame_is_refused_unless_the_browser_loads_it_as_an_iframe` (5 cases), `test_frame_script_refuses_to_run_the_widget_when_not_framed` |
| P8 | Messages: validated source, origin and content | The frame posts only `{source: "johanna-chart", state, reason}` to the exact parent origin. The parent accepts a message only if `event.source` is its own frame's window **and** `event.origin` is the chart origin, and only the words loading, ready or failed (with an allowlisted reason). Nothing else is read. | `test_chart_messages_cannot_influence_data_risk_sizing_or_orders` (forged messages with prices, volumes and orders: no state change, no request, ticket unchanged); static check that the frame posts only to `parentOrigin` and uses no `fetch`/`XMLHttpRequest` |
| P9 | No chart value reaches market data, the Risk Engine, sizing or execution | No backend module except the renderer and the router imports `chart_frame`; the only frontend consumer is the order ticket, for mount, symbol and timeframe; the `johanna:chart-state` event has no listener; the Risk Engine and broker gateway read MT5 only | `test_chart_data_never_reaches_risk_or_execution_code`, P8 test |
| P10 | Lifecycle | One frame element; re-pointed (never duplicated) on symbol or timeframe change; detached on navigation; clear failure state; the rest of the page keeps working when the chart fails | `test_instrument_and_timeframe_changes_repoint_the_same_frame`, `test_navigation_away_and_back_never_duplicates_the_chart`, `test_chart_failure_shows_a_clear_state_and_nothing_else_stops`, `test_chart_stays_visible_at_smaller_window_sizes` |
| P11 | Attribution and data labelling | TradingView attribution text in the frame; working link in Johanna's caption; caption states "TradingView reference FX_IDC:… Not Exness …c prices; orders use MT5 quotes only" | `test_frame_is_served_with_its_own_narrow_policy`, `test_chart_is_one_isolated_frame_beside_the_ticket` |

## 4. Defects found and fixed in this review

| ID | Defect | Severity | Fix |
|---|---|---|---|
| R6-F1 | The sandbox allowed `allow-popups allow-popups-to-escape-sandbox` together with `allow-same-origin`. The widget's script could open a window at the frame's origin (Johanna's other loopback name), unsandboxed, and script it. That window could be a Johanna sign-in page, so a password typed there could be read; with a session on that host name, it could reach the API. | High (third-party code reaching a Johanna origin) | Popups removed from the sandbox. The attribution link moved to Johanna's caption. Test tightened to the exact set `{allow-scripts, allow-same-origin}`. |
| R6-F2 | `/chart-frame` could be opened as a top-level page, where no sandbox applies and the widget runs with full popup and navigation rights at the other loopback origin. | Medium (needs the user to open the URL) | The server refuses `Sec-Fetch-Dest` other than `iframe`; the frame script refuses to run the widget when not framed. |

## 5. Residual risks (accepted or for the reviewer)

1. **Two host names, one server.** The frame origin is a Johanna origin too. If the user signs in
   on **both** `127.0.0.1` and `localhost`, the widget's script (in the frame, same origin as
   one of them) shares that origin's storage. `connect-src 'none'`, no popups and the
   no-top-navigation sandbox leave it no way to reach the API or another window. A separate port
   or host for the frame would remove this entirely; that is a deployment change, not made.
2. `style-src 'unsafe-inline'` in the **frame** CSP (the widget sizes its own iframe with inline
   styles). It is not in Johanna's CSP.
3. `img-src 'self' data:` in the frame lets a script make GET image requests to its own origin.
   Johanna's state-changing routes are POST with CSRF, and GET API routes need a session (none
   on the frame host by default).
4. Clients that send no `Sec-Fetch-Dest` header are served (older browsers). The frame-script
   check (P7) still applies.
5. TradingView's licence: display only, no price referencing, not used in risk management
   (Terms section 4). The code enforces the data side (P9). Compliance with the licence's other
   terms is the owner's responsibility.

## 6. Results

The exact runs are recorded in `2026-12-10_FINAL_VERIFICATION_REVIEW_PACKAGE.md` §6. The R-6
tests above are part of `tests/test_chart_frame.py` (21 test items: 15 earlier, plus
6 new ones, which are the 5 destination cases and the frame-script check) and
`tests/test_browser_trading_workspace.py`.

## 7. Independent review

| Reviewer | Date | Outcome |
|---|---|---|
| | | |

Not reviewed. To be filled in only by an independent reviewer.
