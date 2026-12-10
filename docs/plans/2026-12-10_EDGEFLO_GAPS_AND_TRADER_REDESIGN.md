# EdgeFlo gaps and minimalist Trader redesign (2026-12-10)

These are Johanna's own implementations of the interaction patterns noted in the EdgeFlo
audit. Johanna's black, charcoal and lime identity is kept. No EdgeFlo branding, assets, code
or copy is used. Real data only. No new dependencies.

## Owner decisions (2026-12-10)

- Guardrails apply to **manual orders and opportunities**.
- Limit values are set **by the owner in Configuration**. An empty value is not applied, and
  Claude invented no values.
- **MT5 history import: build and enable it** (read-only). This is the owner's decision ahead
  of Milestone D. Nothing in development or tests connects to a real account.
- Consecutive-loss protection is **enforced** by the guardrails from broker-verified outcomes.
- Excluded: override with a reason, auto-split, pricing, testimonials.
- Screenshot review (later on 2026-12-10):
  - The Trading page eyebrow reads **Trading**. A page that is its own navbar tab takes the
    tab's name (`pageHeading` in `shared/format.js`).
  - Trade Journal, for traders: the empty record card is replaced by an
    **administrator-only** notice that links to the Broker Journal. `POST /api/trades` stays
    administrator-only.
  - Trade Journal banner: "A record here is not an order: nothing is sent to your broker from
    this page." It no longer claims that Johanna never places orders.
  - Numbers use a **decimal point everywhere**, with a space between thousands as MT5 shows
    money ("1 000.00"), whatever the browser's locale (`decimal` in `shared/format.js`).
  - The Performance page is renamed **Journal Statistics (manual)**, with the tab "Journal
    Statistics". It reads the manual trade journal; broker-verified figures are on Results.
    Its boxes align label and number at the same height.

## The seven gaps

| # | Gap | Where |
|---|---|---|
| 1 | Daily guardrails and "Today's discipline" | `risk/guardrails.py`, `/guardrails/today`, Home and Risk Protection |
| 2 | News/event check on manual orders | `risk_engine._manual_event_risk` |
| 3 | Journal calendar, emotion and mistake tags, screenshots, MT5 import | Broker Journal (`trader/review.js`), `backend/trader_journal.py`, `execution/broker_history.py` |
| 4 | Profit factor, period filter, money / % / R | Results |
| 5 | AI weekly review and trade reflection (no signals; rule-based when AI is off) | Results, Broker Journal |
| 6 | Plan statistics and active plan | Results, Trading page |
| 7 | Notebook templates, pins and search; Sanctuary focus timer; price alerts. Economic calendar rows now show actual / forecast / previous when the source publishes them. A month view of the economic calendar is not possible: the source is saved as weekly snapshots. The month view is built for the trade journal. | Notebook, Sanctuary, Price Alerts |

## Trader redesign

- **Navbar:** Home, Trading, Opportunities, Positions, Journal, and More (everything else).
- **Home:** risk verdict first (never "clear" while anything is unverified), today's discipline,
  account, positions, opportunities.
- **Trading:** TradingView chart dominant, compact ticket, risk verdict, active plan, and
  positions and orders below (`docs/TRADINGVIEW_CHART_INTEGRATION.md`).
- **Risk Protection:** verdict, today's discipline, drawdown meters; all rules in a disclosure.
- **Positions:** broker positions with their protection, orders placed through Johanna,
  journal records, broker sync.
- **Motion:** subtle (rise, pulse, meter fill). Everything stops under
  `prefers-reduced-motion`.
- Admin keeps every page. New admin pages: Manual Order Risk Policy, Orders & Reconciliation.
  Backend permissions are unchanged except for the new routes, whose rules are in
  `auth/permissions.py`.

Pages not restyled in this pass keep their current layout: Markets, Agent, Intelligence,
Academy, Settings, News. They share the same tokens and navbar.
