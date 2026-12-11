# TradingView chart integration (display only)

Date: 2026-12-10. Status: implemented in the working copy; not deployed; needs owner review,
including an independent review of the security change in section 6 (RD-13: not self-reviewed).

## 1. What was chosen

**TradingView's free Advanced Chart widget**, embedded with its documented iframe embed:

```html
<script src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js" async>
  { ...JSON configuration... }
</script>
```

Sources (read 2026-12-10):

- Widget docs: https://www.tradingview.com/widget-docs/widgets/charts/advanced-chart/
- Legacy embed with its full JSON example ("Widget format: iframe"):
  https://www.tradingview.com/widget-docs/widgets/charts/legacy-advanced-chart.md and the
  "Technical analysis" demo page.
- Terms of Use, sections 3, 4 and 12: https://www.tradingview.com/policies/

TradingView now presents the Advanced Chart as a Web Component and says that "existing embeds keep
working". Johanna uses the documented iframe embed (above) because its option names are
published in full. The Web Component's script URL, tag name and attributes appear only in the
browser constructor, which needs sign-in, so they could not be verified. Not used:

- the Advanced Charts library;
- Trading Platform;
- any paid plan, API or unofficial download.

## 2. Licensing and usage assumptions

These are assumptions to confirm. They are not legal advice.

| Topic | What TradingView says | How Johanna complies |
|---|---|---|
| Cost | The widget is free; upgraded TradingView plans do not change widget data. | No subscription, no API key, no account. |
| Data use | Market data is licensed for **display only**, for personal or internal business purposes. It prohibits non-display use, including "automated trading", "algorithmic decision-making", "price referencing" and use "in operations control or risk management programs". | No value from the chart is read by Johanna. The strategy engine, the Risk Engine and the broker gateway use MT5 data only (section 5). |
| Data access | "We don't have an API that gives access to data"; data cannot be downloaded or exported. | Nothing is extracted. The frame reports only `loading` / `ready` / `failed`. |
| Attribution | Attribution "should remain as was originally designed and intended"; removal or change is not self-service. | The "Track all markets on TradingView" link and the logo stay visible and unstyled. |
| Internal endpoints | Section 12 forbids querying internal or undocumented endpoints. | Johanna loads only the documented script; it never builds widget URLs itself. |
| Private desktop use | Not addressed in the widget documentation. | **Open question for the owner.** The display-only licence covers "personal or internal business purposes". Johanna is a private, single-user application on loopback. |
| Availability | TradingView may change or discontinue a service without notice. | The chart has a clean unavailable state, and nothing else depends on it. |
| Privacy | "Widgets do not set any cookies." TradingView receives the embedding page URL, widget type, symbol and IP address. | The frame is served under the loopback name with `Referrer-Policy: no-referrer`. TradingView sees a loopback URL, the symbol and the IP address. |

## 3. Symbol mappings

Exness Standard Cent symbols (the `c` suffix) are not listed on TradingView. The chart uses
**reference symbols** and says so under the chart: *"Chart: TradingView reference FX_IDC:EURUSD.
Not Exness EURUSDc prices; orders use MT5 quotes only."*

| Johanna instrument | TradingView reference | Source of the mapping |
|---|---|---|
| EURUSDc | `FX_IDC:EURUSD` | TradingView's own EURUSD page charts `FX_IDC:EURUSD` |
| GBPUSDc | `FX_IDC:GBPUSD` | same feed |
| USDJPYc | `FX_IDC:USDJPY` | same feed |

TradingView labels this feed "ICE" and shows "Indicative data" (seen in the browser,
2026-12-10). Forex data in widgets is real-time per the widget FAQ, but it is **not** Exness bid/ask. No
`EXNESS:` symbol was found. The allowlist is in `src/johanna/backend/chart_frame.py`
(`SYMBOLS`); any other symbol is refused with HTTP 400.

Timeframes: M1, M5, M15, M30, H1, H4, D1 and W1 map to widget intervals 1, 5, 15, 30, 60,
240, D and W (`INTERVALS`). Others are refused.

## 4. Configuration

All option names come from TradingView's documented JSON example:

| Option | Value | Why |
|---|---|---|
| `symbol`, `interval` | from the allowlists | Johanna's selector decides |
| `theme` / `backgroundColor` | `dark` / `rgba(9, 11, 9, 1)` | Johanna's charcoal |
| `style` | `"1"` | candlesticks |
| `timezone` | `Africa/Johannesburg` | Johanna's trading day (SAST); verified on screen as UTC+2 |
| `hide_side_toolbar` | `false` | the drawing tools (trend lines, horizontal/vertical lines, ranges, text, measure) |
| `withdateranges` | `true` | 1D … All range bar |
| `allow_symbol_change` | `false` | the instrument is chosen in Johanna only |
| `save_image` | `false` | would upload a chart snapshot to TradingView |
| `calendar`, `show_popup_button` | `false` | not needed; fewer popups |
| `autosize`, `locale`, `support_host` | `true`, `en`, `https://www.tradingview.com` | as documented |

Seen working in the browser on 2026-12-10: candlesticks, the timeframe menu, the Indicators
dialog, the drawing toolbar, the volume pane, zoom and scroll, and dark theme.

**To change the widget**, edit `widget_config()` in `chart_frame.py`, using documented options
only. To add an instrument, add it to `SYMBOLS` in `chart_frame.py` **and** `TV_SYMBOLS` in
`web/shared/tv_chart.js`. Then run `tests/test_chart_frame.py` and
`tests/test_browser_trading_workspace.py`.

## 5. Data separation

| Responsibility | Source |
|---|---|
| Chart display and visual analysis | TradingView (inside the chart frame only) |
| Strategy evaluation, opportunities, market-data freshness | Johanna's MT5 market-data pipeline (unchanged) |
| Account, quotes for orders, sizing, margin, orders, positions | MT5 via the Risk Engine and the broker gateway (unchanged) |

Enforced by code and tests (`tests/test_chart_frame.py`):

- No backend module outside the frame renderer mentions TradingView, except comments in the
  router and the permission table. Risk, execution, intelligence and persistence never mention it.
- Only `tv_chart.js` (parent) and `frame.js` (frame) handle chart messages. The parent accepts
  messages only from its own frame window and the expected origin, and reads only a state word.
- The order ticket's request body is built only from what the trader typed. It never uses the
  chart component.
- The top bar's "MT5 data: Live" and the bid/ask beside it come from Johanna's MT5 quotes, not
  from the chart.

## 6. Integration and security (the change to review)

Johanna's main page keeps a strict policy: `script-src 'self'`, `connect-src 'self'`,
`frame-ancestors 'none'`. The official embed script would normally run in the host page. Running
it inside Johanna's signed-in origin would give third-party code the user's session (it could
call Johanna's API, including the order endpoints). So:

1. Johanna serves a small, **data-free** page, `GET /chart-frame?symbol=…&timeframe=…&parent=…`.
   It is rendered server-side from the allowlists and carries no user, account or market data.
2. The Trading page loads it **from the other loopback host name**: Johanna open at
   `http://127.0.0.1:PORT` frames `http://localhost:PORT/chart-frame`, and the other way round.
   These are different origins, so the TradingView script runs outside Johanna's origin:
   - It cannot read the parent page.
   - It cannot read Johanna's storage.
   - It cannot read Johanna's session cookie (`HttpOnly`, `SameSite=Strict` and host-only).
3. The frame page's own CSP:
   - `default-src 'none'`.
   - `script-src 'self' https://s3.tradingview.com`.
   - `frame-src https://www.tradingview-widget.com https://s.tradingview.com`. These are the hosts the
     official script uses; the second is its built-in fallback, read from the script.
   - **`connect-src 'none'`**: the frame document cannot make any request.
   - `form-action 'none'`, `base-uri 'none'`.
   - `frame-ancestors` set to the exact Johanna origin that asked for it (validated server-side:
     loopback, the other host name, the same port).
4. The iframe sandbox is `allow-scripts allow-same-origin` (tightened 2026-12-10, R-6 review:
   popups removed). Because the frame is already cross-origin, `allow-same-origin` only keeps
   the frame's own other-loopback origin. **Why no popups:** a popup opened by the widget's
   script would open at the frame's origin, outside the sandbox, and that script could then
   script it; for example, a Johanna sign-in page on the other host name. The TradingView
   attribution is one working "Track all markets on TradingView" link in Johanna's own caption
   directly under the chart (`rel="noopener noreferrer nofollow"`); it is not repeated inside
   the frame (a second, non-working copy was removed on 2026-12-10). Never
   allowed: popups, forms, top navigation, modals, downloads.
4a. **Top-level loading is refused** (2026-12-10). Opened as a page of its own, no sandbox would
   apply. The server answers 400 when the browser states any `Sec-Fetch-Dest` other than
   `iframe`. A client that sends no such header is still served, but the frame script then
   checks `window.top === window.self` and refuses to load the widget.
5. **Johanna's main CSP gains one directive**: `frame-src` naming the exact other-loopback origin on
   the same port (served from `127.0.0.1:8765` it is `frame-src http://localhost:8765`, and the
   reverse); any other host name gets `frame-src 'none'` (hardened 2026-12-10 after the R-6
   findings; previously `http://127.0.0.1:* http://localhost:*`). `script-src 'self'` and
   everything else are unchanged.

**Tried first and rejected:** an opaque-origin sandbox (no `allow-same-origin`) on a
same-origin frame. The widget's own nested frame inherits the sandbox and rendered blank, as seen
in the browser. A same-origin frame without that sandbox would have exposed the session.

**Limitation:** the chart works only when Johanna is opened at `http://127.0.0.1` or
`http://localhost`, which is how the desktop application runs. Under any other host name the
page shows "The chart works only when Johanna is opened at http://127.0.0.1 or
http://localhost". Nothing is relaxed to make it work.

`/chart-frame` is `PUBLIC` in the permission table: the other host name has no session cookie by
design. The page is data-free, and the API stays protected under both names (tested).

## 7. Component behaviour (`web/shared/tv_chart.js`)

- **Single instance.** There is one iframe element. `mountTvChart` attaches it to the page's
  stage. Mounting again on the same stage does nothing. Leaving the page unloads it.
  Navigating away and back never duplicates it (tested three round trips).
- **Instrument and timeframe changes** change only the frame's address. The rest of the page,
  the ticket and the Risk Engine validation are untouched. The ticket's instrument selector and
  the chart selector stay in sync.
- **Resizing.** The chart fills its container (`autosize`). The layout stacks the ticket under
  the chart below 1100 px. Tested at 1440, 1024 and 800 px wide.
- **Persistence (Johanna-managed).** Only the last instrument and timeframe, in the browser's
  local storage (`johanna.chart.v1`).
- **Persistence (TradingView-managed).** TradingView's documentation says nothing about saving
  drawings or indicators in the free widget. Johanna does **not** save chart drawings or
  indicator settings, and does not claim to. Drawings should be treated as lost when the
  instrument, the timeframe or the page changes. Lasting analysis belongs in the Notebook,
  which Johanna does save.

## 8. Failure handling

The overlay reads "Chart unavailable" plus a reason and a **Try again** button. It always adds:
"Johanna's analysis, risk checks, positions and journal keep working." The reasons:

| Situation | Reason shown |
|---|---|
| Offline (browser reports offline, or goes offline) | "This computer appears to be offline." |
| Script blocked or unreachable | "TradingView's chart script could not be loaded." |
| No answer within 20 s (frame) or 25 s (page) | "TradingView did not answer in time." |
| CSP violation on a TradingView host | "The browser blocked the TradingView chart." |
| Wrong host name | the 127.0.0.1 / localhost message |
| Bad instrument or timeframe | the server refuses with 400 and the page times out to the unavailable state |

No price is ever drawn by Johanna in place of the chart. No fake data is substituted.

## 9. Not available in the free widget (as embedded)

- Saving drawings or chart layouts across reloads (not documented for the widget).
- Programmatic control (drawing levels from Johanna, reading prices). There is no API, and the
  terms prohibit non-display use.
- Pine scripts and strategies ("cannot be added to the Advanced Chart widget", widget FAQ).
- Exness Standard Cent symbols.
- Chart templates beyond what the widget's own menus offer.

## 10. Files

- `src/johanna/backend/chart_frame.py` (new): allowlists, configuration, frame CSP, rendering.
- `src/johanna/backend/api.py`: `/chart-frame` route, `chart/frame.js` and `chart/frame.css`
  assets, `frame-src` in `_CSP`.
- `src/johanna/backend/auth/permissions.py`: `/chart-frame` is public.
- `src/johanna/web/chart/frame.js` and `frame.css` (new): run inside the frame only.
- `src/johanna/web/shared/tv_chart.js` (new): the reusable component.
- `src/johanna/web/trader/order_ticket.js`: the Trading workspace layout.
- `src/johanna/web/styles/workspace.css`: `.tv-chart*` and `.tw-*`.
- Tests: `tests/test_chart_frame.py` (14) and `tests/test_browser_trading_workspace.py`
  (chart tests).
