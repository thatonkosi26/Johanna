# UX redesign screenshots (2026-12-09)

Full-page screenshots of every page, taken as a trader and as an administrator.

- `before/`: taken before the trader-first redesign.
- `after/`: taken after it, from the code copied back on 2026-12-09.

All data is synthetic: a fake MT5 terminal, throwaway accounts, and temporary journal and accounts databases. No live terminal, broker account or production data was used. Prices, balances and names on screen are fixtures.

Capture method: a headless Chromium browser driven by the test harness (`tests/browser_harness.py`) at 1,430 px wide.

`after/` has four administrator pages that `before/` lacks: Market Operations, How the Engine Works, and Risk Proposals and Decision Log (both moved from the trader workspace). `before/admin-as-trader-view-overview.png` shows the former Overview as an administrator saw it.

These screenshots are evidence for review R-7. They do not mean the redesign is accepted.
