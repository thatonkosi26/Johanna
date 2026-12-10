# Johanna: Complete UI/UX Redesign — Audit and Design Specification

**Date:** 2026-12-09 · **Status:** audit and specification only; **no implementation is authorised**. Nothing in the repository was changed to produce this document (it is the only file created).
**Written for:** the owner (approval decisions) and the future implementer.
**Evidence labels:** **[V]** verified in the repository on 2026-12-09 (tree `1669a1dd…`); **[E]** observed on EdgeFlo's public site; **[P]** proposal; **[U]** unknown or unverifiable; **[B]** needs new backend work.

---

## Part 1 — Executive design vision

**Today.** Johanna is a research workstation that happens to have a premium landing page. The authenticated app exposes engineering vocabulary on almost every screen ("T6", "R7", "Phase 4", "UNVERIFIED_RESEARCH", "closure evidence", reason codes, fingerprints), and its eight-destination navigation mixes trader tasks (watchlist, account) with research and operations (shadow research, costs & evidence, system safeguards) **[V]**. Status honesty is excellent — nothing is shown as positive unless the backend confirms it — and that discipline must survive the redesign.

**Proposed.** Two experiences on one design system:
- **Trader experience:** answers five questions in plain language — *How is my account? What is Johanna doing? What is open? Why is trading allowed, restricted or paused? How have I performed?* Technical evidence stays one click away ("Why?"), never in the first view.
- **Administrator workspace:** a clearly separated, permission-gated area holding everything research and engineering: strategies, replay, data quality, Risk Engine diagnostics, decision records, operations, configuration.
- **Public landing:** a premium, risk-honest presentation of Johanna, separate from the app, sharing the design system.

**Non-negotiables carried into every screen:**
1. The UI displays backend state; it never infers, simulates or upgrades it ("never appear operational or safe when the backend cannot confirm it").
2. No frontend control can loosen a backend safety control. Preferences are shown as preferences.
3. Unavailable is never shown as zero.
4. Execution is disabled today **[V]**; the UI says so wherever execution would matter, until the backend reports otherwise.

**Critical prerequisite found by the audit:** there is **no real authentication or role model in the backend** **[V]** (Part 3 §3.13). The administrator/trader separation the brief requires ("enforced by backend authorisation") therefore needs new backend work before the admin workspace can be safely separated. Until then, the redesign can reorganise navigation but must not claim role separation.

---

## Part 2 — EdgeFlo reference analysis

> **Revision 2026-12-09 (later):** the owner supplied six EdgeFlo screenshots and a floating glass navbar reference. The visual observations, and the desktop-first floating-navbar direction that replaces parts of Parts 4, 7 and 8, are in **Part 14**. Where Part 14 conflicts with earlier parts, Part 14 wins.

**Method and limits.** EdgeFlo's public pages were read on 2026-12-09: `/` (landing), `/pricing`, `/broker`, `/features/smart-trading-platform`. The fetch returned page **text and structure only**: CSS, fonts, colours, scripts, rendered visuals, hover states and animations were **not observable** **[U]**. The authenticated app (`app.edgeflo.com`) was not accessed (no login attempted). Every visual statement below is therefore either an observed structural fact **[E]** or a design principle Johanna should adopt on its own merits **[P]** — not a description of EdgeFlo's visuals.

| # | Topic | Observed on EdgeFlo **[E]** | Adaptation for Johanna **[P]** |
|---|---|---|---|
| 1 | Page structure | Landing order: promo bar → nav → hero (eyebrow, large H1, one-line value proposition, one primary CTA) → integration/logo strip → problem/solution pair → tabbed "all your tools" explorer (11 tabs incl. Guardrails, Journal, Dashboard, Performance) → mid-page CTA → "Before / During / After your trading day" → AI-coach section → testimonials → CTA → audience segments → FAQ → 3-step onboarding → closing CTA → footer | Keep the *storytelling rhythm* (hero → what it does → how it works → preview → safety → CTA). **Drop** promo bars, countdowns, testimonials, broker counts and outcome claims (Johanna has none that are evidenced) |
| 2 | Navigation | Top nav: Features, Pricing, Supported Brokers, Resources; right: Log In, Sign Up / Get Started. Sticky/dropdown behaviour not observable | Public nav: Platform, How it works, Safety, (Docs later); right: Sign in, primary CTA |
| 3 | Dashboard composition | Described (not shown) app dashboard: win rate, average R, profit factor, P&L in R/%/$, a global timeframe filter (Day/Week/14D/30D), equity curve, discipline summary, recent trades, session breakdown (London/NY), calendar-style journal, news calendar | Adopt: **global period filter**, R-based metrics alongside currency, equity curve, discipline/guardrail summary, session breakdown. Only where Johanna has data (Part 6) |
| 4 | Cards and hierarchy | Card grids (features, 4 segment cards), numbered 01/02/03 steps, comparison table with checkmarks, two-tier pricing | Numbered "how it works" steps; restrained card use (Part 8) |
| 5 | Typography / spacing | Not observable | Johanna defines its own (Part 8) |
| 6 | Charts | Not observable (only described) | Part 8 chart standards |
| 7 | Hover / interactive states | Not observable | Part 7 |
| 8 | Transitions / animation | Observable only: a live countdown and a client-side tab explorer | Tabbed feature explorer on the landing page is a good pattern; no countdowns |
| 9 | Modals / drawers | Not observable | Part 8 |
| 10 | Responsive | Not observable | Part 8 |
| 11 | Loading / empty states | Not observable | Part 8 |
| 12 | Interaction patterns | Problem → solution framing; "Guardrails" as a named product concept that *blocks* bad trades; before/during/after daily flow; risk disclaimer in every footer ("not a broker", "no financial advice", "past performance…") | "Guardrails" maps naturally onto Johanna's Risk Engine + policy (Part 4/6); before/during/after maps onto the agent's cycle; a risk disclosure in every footer |

**Content Johanna must not adapt:** testimonials, performance or loss-avoided figures, "pays for itself" claims, broker-count claims, promotional timers, founder credibility stats. Johanna has no such evidence, and the brief forbids inventing it.

---

## Part 3 — Existing Johanna frontend audit **[V]**

| # | Item | Finding |
|---|---|---|
| 3.1 | Framework | **None.** Vanilla JavaScript ES modules, no build step, no bundler, no `package.json`. Served as static assets by the Python backend (`/assets/...`) |
| 3.2 | Entry points | `src/johanna/web/index.html` (one document) → `app.js` (`type="module"`) |
| 3.3 | Routing | Hash routing. Public routes: `""`, `#home`, `#signin`, `#signup` (`app.js` `isPublicRoute`). App routes are page ids in `state.page`; `ROUTE_ALIASES` redirects retired pages |
| 3.4 | Pages | App: `overview`; Market Analysis → `charts`, `markets`, `calendar`; Opportunities → `risk` (current candidate), `signals` (decision log); Positions → `positions`, `account`; `history` (trade history / manual logbook); `strategies`; `analytics` (labelled Performance; actually shadow research); Configuration → `configuration`, `config-risk`, `config-sessions`, `config-management`, `config-restrictions`, `control` (System & Safeguards), `evidence` (Costs & Evidence incl. DQ-A workbench), `settings`. Public: landing, sign in, sign up |
| 3.5 | Component hierarchy | String-template rendering into `#main-content` (`pages.js` `render`), per-domain modules (`overview.js`, `risk.js`, `decisions.js`, `trades.js`, `shadow.js`, `strategies.js`, `configuration.js`, `control.js`, `cost_risk.js`, `cost_workbench.js`, `decision_cycle.js` …). Shared helpers: `format.js` (`esc`, `pageHeading`, `emptyState`, `statusBadge`, `icon`), `components.js` (`opsChip`, five-state status taxonomy) |
| 3.6 | Styling | One hand-written `styles.css` (~98 KB, ~750 lines of dense rules), CSS custom properties, `color-mix`, `:has`, `backdrop-filter` |
| 3.7 | Tokens | **Two layered token sets.** Legacy blue set (`--accent: #71a7d2`, `--bg: #0b1016`, plus a light theme) is **overridden** by the "visual refresh" set at line ~113: `--bg #090b09`, `--sidebar #10130f`, `--panel #151914`, `--panel-raised #1c2119`, `--line #292f25`, `--line-soft #20251d`, `--text #f5f6f2`, `--muted #a0a49a`, `--dim #686e63`, **`--accent #a3f000`** (lime), `--green #35d58a`, `--red #f06464`, `--amber #e9b44c`, `--radius 12px`; lime hover `#b5ff21`. The light theme is effectively disabled (forced dark). Fonts: `Inter, "Segoe UI", Roboto…` (Inter is not bundled: system fallback) and a system monospace stack |
| 3.8 | Charts | **Custom canvas** candlestick chart with overlays, zoom/pan (`chart.js`, `overlay.js`). No chart library |
| 3.9 | Animation | CSS only: a few `transition`s (sidebar slide, toggles, buttons), one `@keyframes spin` loader; a global `prefers-reduced-motion` rule disables transitions and animations. No animation library |
| 3.10 | Icons | Inline SVG path strings (`ICONS` in `state.js`, `PUBLIC_ICON_PATHS` in `app.js`); stroke style, 1.6–1.7 px. No icon library, no emoji |
| 3.11 | State | One module-level `state` object (`state.js`), hooks registry (`hooks.js`), localStorage for UI conveniences (sidebar collapsed) |
| 3.12 | API integration | `fetch` with `cache: "no-store"`; `fetchJson` with timeout and abort; **pollers** with no overlap, exponential backoff and pause when hidden (`polling.js`). JSON endpoints are allow-listed per method in `api.py` (e.g. `/api/dashboard`, `/api/market/*`, `/api/account/summary`, `/api/account/instruments`, `/api/risk/proposal`, `/api/decision/cycle`, `/api/journal/decisions`, `/api/shadow/*`, `/api/costs/readiness`, `/api/costs/workbench`, `/api/monitoring/*`, `/api/notifications`, `/api/operations/readiness`, `/api/reconciliation/links`, `/api/configuration`, `/api/trades`, `/api/preferences`, `/health`, `/status`) |
| 3.13 | Authentication / authorisation | **No backend authentication.** The backend protects itself by binding to loopback and checking `Host`/`Origin` (`_LOOPBACK_HOSTS`, JSON body checks); any local client is fully trusted. The sign-in screen is a **client-side demo**: it compares the form against a username and password **hard-coded in `app.js`** and sets a `sessionStorage` flag (`johanna.demo.session.v1`). The page itself says "not production authentication". **Security finding:** the hard-coded credentials are delivered to every browser that loads the app; they must be removed (and, if that password is used anywhere else, changed) before any non-local exposure |
| 3.14 | Roles / permissions | **None** (no user, role or permission concept in backend or frontend). The DQ-A workbench has a per-session token for its own writes only |
| 3.15 | Dashboard data | `/api/dashboard` and `/status` (application, services, health, execution flags, preferences); `/api/account/summary` (balance, equity, credit, profit, margin, free margin, margin level, leverage, currency — from MT5 `account_info`, validated); `/api/market/quotes`, `/bars`, `/analysis`; `/api/risk/proposal`; `/api/decision/cycle`; `/api/journal/decisions`; `/api/trades` (manual logbook incl. calculated P&L where verifiable); `/api/shadow/*`; `/api/operations/readiness`; `/api/notifications` (dashboard inbox; nothing sent automatically) |
| 3.16 | Loading / error / empty states | Strong and consistent in principle: `emptyState`, `NOT CHECKED`/`UNAVAILABLE`/`INACTIVE` chips with shape + text (not colour alone), backend error banner with retry, analysis age, stale quotes. Visual quality uneven |
| 3.17 | Responsive | ~26 media queries (breakpoints at 1180/1100/1000/900/760/650/600 px); off-canvas sidebar with scrim below ~900 px; landing has mobile rules |
| 3.18 | Reusable | Pollers, `fetchJson`, `esc` (XSS-safe templating), status taxonomy/`opsChip`, chart engine, focus-visible rings, skip link, reduced-motion rule, sidebar collapse persistence, public landing structure |
| 3.19 | Needs redesign | Token layering (two sets), 9–11 px text sizes throughout (`font-size: 9px/10px` labels), dense panels, engineering vocabulary, navigation grouping, overview composition, performance page (it is shadow research), positions page (placeholder) |
| 3.20 | Missing backend | Authentication, users, roles, server-side authorisation; agent activity/status stream; open positions (broker monitoring not activated); realised performance from executed trades (no execution; only manual logbook); kill switch; consecutive-loss / trade-count / daily-profit guardrails; notification delivery |

**Tests:** 22 real-browser test modules drive the UI through Edge/Chrome DevTools (`tests/browser_harness.py`) and assert ids, roles, status texts and safety copy **[V]**. Any redesign must update these deliberately, never weaken them.

---

## Part 4 — User roles and navigation

### 4.1 Roles **[P][B]**
| Role | Can | Cannot |
|---|---|---|
| **Trader** (standard user) | View account, agent status, positions, markets, journal, performance, guardrails; edit *personal preferences*; record manual trades | See research/engineering tools; change risk policy, cost evidence, scheduler, execution, configuration |
| **Administrator** | Everything above + admin workspace | Bypass the Risk Engine, cost gate, D16 or execution policy (no role can — these are code-level controls) |

Enforcement **must be server-side**: every `/api/...` route gets a required role; admin routes reject trader sessions with 403. This needs: a user store, password hashing, server sessions or tokens, CSRF protection for state-changing routes, and role checks in `api.py` **[B]**. Until it exists, the "admin workspace" is navigation grouping only and must be labelled as such internally.

### 4.2 Trader navigation (evaluated against the brief) **[P]**
| Brief item | Recommendation | Backed by today |
|---|---|---|
| Dashboard | Keep | Partly (Part 6) |
| Markets | Keep: watchlist + chart + calendar in one place | Yes (`markets`, `charts`, `calendar`) |
| Autonomous Agent | Keep, but name the honest state: "Agent" page shows *what runs, what it decided, why* | Partly: decision cycle on request; scheduler OFF **[B]** for autonomy |
| Open Positions | Keep | **No data** until broker monitoring/execution exist **[B]**; show an honest inactive state |
| Journal | Keep: manual trade logbook + (later) agent trade records | Yes (`/api/trades`) |
| Performance | Keep, but **from executed/logged trades only**; move shadow research to admin | Partly (logbook P&L) |
| Guardrails | Keep — strongest concept; merges risk policy, restrictions, readiness | Yes (policy and readiness), partly **[B]** |
| Settings | Keep: personal preferences only | Yes (`/api/preferences`, workstation prefs) |
| *(add)* Notifications | Top-bar notification centre, not a nav item | `/api/notifications` (inbox) |

Grouping: **Overview** (Dashboard) · **Trading** (Agent, Positions, Markets) · **Review** (Journal, Performance) · **Safety** (Guardrails) · footer: Settings, profile menu.

### 4.3 Administrator workspace **[P]**
Separate area entered from the profile menu ("Admin workspace"), with its own sidebar and a persistent "ADMIN" header band so it is never confused with the trader view.

| Section | Surfaces existing modules **[V]** |
|---|---|
| Admin Dashboard | `/api/operations/readiness`, service status, health |
| Research Workbench | DQ-A cost workbench (`cost_workbench.js`), cost readiness |
| Strategies | `strategies.js`, analysis panel, strategy diagnostics |
| ML & Models | **Nothing exists**; placeholder only after D-ML decisions **[B]** |
| Backtesting & Replay | Replay framework exists offline only (no API) **[B]** |
| Market Data | Market status, bars, closure evidence, data quality, calendar status |
| Risk Engine | Current candidate (`risk.js`), cost & risk (`cost_risk.js`), decision cycle (`decision_cycle.js`) |
| Execution & Operations | Execution policy (disabled), monitoring (inactive), backups, scheduler (`shadow.js` controls) |
| System Health | `/health`, `/status`, services, journal integrity (readiness) |
| Audit & Decision Records | `decisions.js`, `/api/journal/decisions`, shadow evaluations/intents |
| User Management | **Nothing exists** **[B]** |
| Configuration | `configuration.js` (trading profile: preference store, never enforced), sessions, restrictions |

Avoid duplication: "Shadow Research" and "Decision Log" live only in Audit; Guardrails (trader) shows *summaries* of the same backend fields the admin Risk Engine page shows in full.

---

## Part 5 — Complete screen inventory

Legend for data columns: **E** existing backend supports it · **R** existing frontend needs redesign · **N** data available but not exposed · **M** missing backend · **A** admin-only.

### 5.1 Public
| Screen | Purpose | Main content and layout | Interactions | Data / dependencies | Permission |
|---|---|---|---|---|---|
| Landing | Present Johanna honestly | Hero; platform overview; capabilities; how it works (4 steps: monitor → evaluate → assess risk → decide/manage); dashboard preview (static, clearly labelled illustration); safety & risk-first; features; final CTA; footer with risk disclosure | Smooth anchor scroll; tabbed capability explorer; scroll reveals | None (static). **R** (exists in `app.js`) | Public |
| Sign in | Authenticate | Split layout (existing pattern): brand panel + form | Password show/hide; inline errors | **M** real auth | Public |
| Sign up | Request account | Same; **disabled** until user management exists (honest message) | — | **M** | Public |

### 5.2 Trader
| Screen | Purpose | Main content | Required data | Status | Permission |
|---|---|---|---|---|---|
| Dashboard | State at a glance | Part 6 | Part 6 | E/R/M mix | Trader |
| Agent | What Johanna is doing and why | Agent status (Part 6 B); latest cycle per symbol: decision (NO_TRADE / WAIT / REJECT / REVIEW_MANUAL) with plain-language reason; recent decisions timeline; "Run analysis now" (existing on-request cycle) | `/api/decision/cycle`, `/api/journal/decisions`, `/status` | E (on request), **M** for autonomous schedule/heartbeat | Trader (run-now: see D-UX-6) |
| Open Positions | What is open, risk on each | Table: pair, direction, entry, current, size, SL, TP, floating P/L, risk %; row → detail drawer | **M** (monitoring inactive; no execution). Show honest inactive state | M | Trader |
| Markets | Explore instruments | Watchlist cards (bid/ask/spread/session), chart with timeframe switch, economic calendar, "Johanna's view" summary per pair (plain-language market state) | `/api/market/quotes`, `/bars`, `/analysis`, calendar | E/R | Trader |
| Journal | Trade records | Manual logbook list + create/edit/void (existing), P&L where verifiable, filters | `/api/trades` | E/R | Trader |
| Performance | Results | Period filter; equity curve; win rate, profit factor, average R, drawdown, trade count — from journal trades only, each "Not enough data" until computable | `/api/trades` (N: aggregates not computed server-side) | N/M | Trader |
| Guardrails | Why trading is allowed / restricted / paused | Part 6 F, expanded: rules list with category badges (Enforced by Johanna · Your preference · Admin setting · Cannot be overridden), breach history | `/status`, `/api/operations/readiness`, `/api/configuration`, risk policy in proposals | E/R, M (breach history, kill switch, trade-count rules) | Trader (read), Admin (edit where editable) |
| Settings | Personal preferences | Display (timezone, watchlist, default timeframe), notifications (when delivery exists) | `/api/preferences` | E/R | Trader |
| Notifications (panel) | Important events | Drawer from top bar: unread first, acknowledge | `/api/notifications` (read-only list today) | E/R; acknowledge **M** | Trader |
| Profile menu | Account, sign out, admin link | — | **M** auth | M | Trader |

### 5.3 Administrator (all **A**)
| Screen | Main content | Data | Status |
|---|---|---|---|
| Admin Dashboard | Readiness checks, blocking reasons, services, journal integrity, disk space (W3) | `/api/operations/readiness`, `/status` | E/R |
| Research Workbench | DQ-A sessions, provisional evidence, gate simulation ("applies to production: NO") | `/api/costs/workbench`, `/api/costs/readiness` | E/R |
| Strategies | Four strategies, evidence checks, parameters (read-only), diagnostics | `/api/market/analysis` | E/R |
| ML & Models | Placeholder: "No model exists. Research only." | — | M |
| Backtesting & Replay | Placeholder until a replay API exists | — | M |
| Market Data | Feed status, closure evidence, gaps, collector state | `/status`, bars | E/R |
| Risk Engine | Current proposal with every check, cost impact, sizing, allocation | `/api/risk/proposal`, `/api/decision/cycle` | E/R |
| Execution & Operations | Execution policy (DISABLED, code-level), monitoring, backups, scheduler state and audited toggle | `/status`, `/api/monitoring/status`, `/api/shadow/status` | E/R |
| System Health | Health, services, versions | `/health`, `/status` | E/R |
| Audit & Decision Records | Decision log, shadow evaluations/intents/funnel, record detail with fingerprints | `/api/journal/decisions`, `/api/shadow/*` | E/R |
| User Management | Users, roles | — | M |
| Configuration | Trading profile (preferences vs enforced policy), sessions, restrictions | `/api/configuration` | E/R |

---

## Part 6 — Dashboard specification

### 6.1 Layout (desktop ≥ 1280 px) **[P]**
```
┌ Top bar: page title · period filter (Today | Week | Month | All) · notifications · profile ┐
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ A. ACCOUNT OVERVIEW (full width metric row)                                               │
│  Equity (hero) │ Balance │ Floating P/L │ Today's P/L │ Free margin │ Margin used          │
├───────────────────────────────────────────────┬──────────────────────────────────────────┤
│ B. AGENT STATUS (state + plain reason +       │ F. GUARDRAILS SUMMARY                     │
│    last cycle time + next step)               │   Trading permission · risk per trade ·   │
│                                               │   daily loss allowance · news · kill sw.  │
├───────────────────────────────────────────────┴──────────────────────────────────────────┤
│ C. OPEN POSITIONS (table, max 5 rows, "View all")                                         │
├───────────────────────────────────────────────┬──────────────────────────────────────────┤
│ E. PERFORMANCE (equity curve + 4 KPIs)        │ D. MARKETS (3 pair cards: price, spread,  │
│                                               │    session, Johanna's view)               │
├───────────────────────────────────────────────┴──────────────────────────────────────────┤
│ G. RECENT ACTIVITY (timeline, 8 items, "View journal")                                    │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```
Hierarchy: A and B first (account and agent), F always visible above the fold (safety), then C, E/D, G. Tablet: two columns collapse to one in the order A, B, F, C, D, E, G. Mobile: single column; A becomes a swipeable metric strip with equity fixed first.

### 6.2 Sections, data and honesty rules
| Section | Fields | Source **[V]** | Rules |
|---|---|---|---|
| A. Account | Equity, balance, floating P/L (`profit`), free margin, margin used, margin level, currency (USC shown as "US cents" with a USD equivalent toggle) | `/api/account/summary` | Each field shows its own verification state; unverified → "—" with reason tooltip, never 0. Today's P/L **[B]** (needs day-start equity; the Risk Engine computes daily usage internally, not exposed as P/L). "Overall performance" → from Performance (journal) only |
| B. Agent | State, plain reason, last cycle, next step | `/status` (execution flags, services), `/api/decision/cycle`, `/api/shadow/status` | See 6.3 |
| C. Positions | Pair, direction, entry, current, size, SL, TP, floating P/L, risk | **None today** (monitoring inactive) | Honest inactive panel: "Johanna isn't connected to live positions yet. Positions will appear once position monitoring is enabled." No empty table pretending to be live |
| D. Markets | Bid/ask, spread (pips), session open/closed, market state in words | `/api/market/quotes`, `/analysis` | Stale quotes dimmed with age; closed market labelled |
| E. Performance | Equity curve, win rate, profit factor, average R, max drawdown, trade count | `/api/trades` (manual logbook) **[N]** | "Not enough trades yet (n of 20)" until a minimum; never 0 % for "no data"; label source "from your journal" |
| F. Guardrails | Trading permission (execution DISABLED today), risk per trade 0.5 %, daily risk 2 %, max open positions 4, news restriction state, active warnings, kill switch | `/status`, risk policy (in proposals), `/api/operations/readiness`, calendar | Each item tagged by category (Part 4/§6.4). Kill switch: **[B]** — show "Not available yet" rather than a fake toggle |
| G. Activity | Agent state changes, decisions, guardrail events, notifications, journal entries | `/api/journal/decisions`, `/api/notifications`, `/api/trades` | Only real recorded events, each with timestamp and source; no synthetic "Analysing…" events |

### 6.3 Agent states: what is derivable today
| State | Derivable today? | From |
|---|---|---|
| Offline | **Yes** | `/status` unreachable or `state != running` |
| Requires attention | **Yes** | health `degraded`, service in `error`, readiness failing checks |
| Paused / Not running autonomously | **Yes** (and currently the true state) | scheduler disabled, execution DISABLED |
| Waiting for opportunities (last result NO_TRADE) | **Yes, per last cycle** | `/api/decision/cycle` latest result |
| Evaluating risk / Analysing opportunities | **Only during an on-request cycle the UI itself started** | request in flight; **[B]** for background cycles (needs a status/heartbeat stream) |
| Monitoring markets | **Partly** (market data feed live) — but must not imply autonomous decisions | `/status` market monitoring |
| Managing positions | **No** | requires execution + monitoring **[B]** |
| Operational (autonomous) | **No** | requires the live-trading plan W1–W3 **[B]** |

### 6.4 Guardrail categories (shown as text badges with icon, never colour only)
1. **Informational** — status facts (market closed, data stale).
2. **Your preference** — saved in Settings/Trading profile; *never enforced* by the backend today (`trading_config.py` is explicit about this) **[V]**.
3. **Enforced by Johanna** — Risk Engine policy (0.5 %/2 %/4 positions, exposure, costs, data quality).
4. **Admin setting** — requires the admin role **[B]**.
5. **Cannot be overridden** — execution policy and cost gate (code-level; no UI control exists or will be added).

---

## Part 7 — Animation specification

Principles: motion explains a *change in real state*; financial numbers stay legible; nothing animates without a backend event; all non-essential motion is disabled under `prefers-reduced-motion` (the existing global rule is kept and extended).

| Element | Trigger | User sees | Purpose | Duration / easing | Essential? |
|---|---|---|---|---|---|
| Sidebar collapse | Toggle click | Width 240→72 px, labels fade | Space control | 200 ms, ease-out | Essential (state) |
| Active nav indicator | Route change | Lime bar slides to new item | Orientation | 180 ms | Decorative-functional |
| Page transition | Route change | Content fades/rises 4 px | Continuity | 160 ms; none under reduced motion | Decorative |
| Mobile nav | Menu button | Drawer slides in, scrim fades | Navigation | 220 ms | Essential |
| Dropdown / menus | Open | Fade + 4 px drop | Affordance | 120 ms | Decorative |
| Metric update | New value from poller | Brief lime/red tint behind the changed digits only, then fade | Draw attention to change | 600 ms tint; **no number rolling** for prices/equity (rolling misrepresents intermediate values) | Essential cue |
| Chart draw | First load / timeframe change | Line drawn left→right; candles fade | Orientation | 400 ms; instant under reduced motion | Decorative |
| Card hover | Pointer over interactive card | Border lightens, 1 px lift | Affordance | 150 ms | Decorative |
| Skeletons | Data loading | Shimmer blocks shaped like content | Perceived speed | 1.2 s loop; static under reduced motion | Essential (loading) |
| Agent status indicator | Backend state change | Dot changes shape + label; a *slow pulse only in states that are backed by a live heartbeat* | Truthful liveness | 2 s pulse; no pulse when state is not confirmed | Essential |
| Activity timeline | New event | Item slides in at top | Change awareness | 200 ms | Decorative-functional |
| Position drawer | Row click | Drawer slides from right, focus moves in | Detail without losing context | 240 ms | Essential |
| Confirmation dialog | Consequential action | Scale 0.98→1 + scrim | Focus | 160 ms | Essential |
| Toast | Action result / notification | Slides from top-right, auto-dismiss 5 s (errors persist) | Feedback | 200 ms in, 150 ms out | Essential |
| Tooltip | Hover/focus 300 ms | Fade | Explanation | 120 ms | Essential (help) |
| Expandable section | Toggle | Height animates | Disclosure | 180 ms | Decorative |
| Form validation | Blur / submit | Message fades in; field border colour + icon + text | Correction | 150 ms | Essential |
| Landing hero | Load | Headline/CTA stagger; subtle background drift | First impression | 600 ms stagger; drift ≤ 20 px over 20 s; off under reduced motion | Decorative |
| Landing sections | Scroll into view | Fade/rise once | Rhythm | 300 ms, once | Decorative |
| Landing capability tabs | Tab select | Panel cross-fade | Exploration | 200 ms | Decorative-functional |

Implementation: CSS transitions and `@keyframes`, `IntersectionObserver` for reveals, Web Animations API where needed. **No animation library** (none exists; installing one is not authorised and not needed).

---

## Part 8 — Design system

### 8.1 Colour (refines the existing lime set; collapses the two token layers into one) **[P]**
| Token | Value | Use |
|---|---|---|
| `--bg` | `#090b09` (existing) | App background |
| `--surface-1` | `#10130f` (existing sidebar) | Sidebar, top bar |
| `--surface-2` | `#151914` (existing panel) | Cards |
| `--surface-3` | `#1c2119` (existing raised) | Hover, drawers, menus |
| `--border` / `--border-soft` | `#292f25` / `#20251d` | Dividers |
| `--accent` | `#a3f000` (existing lime) | Primary actions, active nav, focus ring |
| `--accent-hover` | `#b5ff21` (existing) | Hover |
| `--accent-ink` | `#10130b` | Text on lime |
| `--accent-soft` | `#a3f00014` | Selected backgrounds |
| `--text` / `--text-2` / `--text-3` | `#f5f6f2` / `#a0a49a` / `#7d8377` | Primary / secondary / muted (raise muted from `#686e63` for contrast ≥ 4.5:1 on `--surface-2`; verify) |
| `--success` | `#35d58a` | Positive P/L, OK — always with sign/icon |
| `--danger` | `#f06464` | Negative P/L, failures |
| `--warning` | `#e9b44c` | Attention |
| `--info` | `#7fb2d9` (from legacy accent, lightened) | Informational |
Gradients: at most the existing faint radial glow on the app background; no glass on data surfaces. Remove the legacy blue token set and the dormant light theme (or re-specify a light theme deliberately later; D-UX-4).

### 8.2 Typography
- Family: **Inter** if self-hosted (no CDN; a font file is an asset, not a dependency — D-UX-3), else the existing system stack. Numbers: `font-variant-numeric: tabular-nums` everywhere financial; monospace only for codes/IDs in admin.
- Scale (rem, base 16 px): Display 40/48 (landing), H1 28/34, H2 20/28, H3 16/24, Body 14/22, Small 13/20, Label 12/16 (uppercase only for short eyebrows). **Minimum 12 px anywhere** (today 8–10 px is common).
- Hero metric 32/40 tabular; card metric 22/28.

### 8.3 Layout
- Spacing scale (px): 4, 8, 12, 16, 24, 32, 48, 64. Card padding 20–24; grid gap 16 (desktop), 12 (mobile).
- Radius: 12 cards (existing `--radius`), 8 inputs/buttons, 999 chips. One radius per component type.
- Content max width 1440 (app), 1200 (landing text 680).
- Grid: 12 columns desktop; 8 tablet; 4 mobile.
- Breakpoints: **sm 640, md 900, lg 1200, xl 1440** (consolidate today's seven).
- Sidebar 240 expanded / 72 collapsed; off-canvas below md.

### 8.4 Components (standards)
| Component | Standard |
|---|---|
| Sidebar | Grouped sections with small headings; icon + label; lime inset indicator on active; collapsed rail shows tooltips; keyboard arrow navigation |
| Top bar | Page title + context line, period filter (where relevant), notifications bell with count, profile menu; global status pills kept compact (App, Market data, Execution) |
| Buttons | Primary (lime fill), Secondary (outline), Tertiary (text), Danger (outline red); 40 px height (44 touch); focus ring 2 px lime, 3 px offset (existing) |
| Cards | Title, optional "Why?" link, content, footer meta (source + updated time). Fewer borders: separate by surface tone |
| Metric | Label, value (tabular), delta with sign + arrow icon, verification state; "—" with reason when unavailable |
| Tables | 48 px rows, sticky header, right-aligned numbers, sign + colour for P/L, row hover, row → drawer |
| Charts | Existing canvas engine restyled: grid `--border-soft`, axis text `--text-3` 12 px, lime for equity line, green/red candles; crosshair tooltip; empty and stale overlays |
| Tabs | Underline lime, keyboard arrows (roving tabindex) |
| Dropdowns / menus | Surface-3, 8 px radius, typeahead |
| Modals | Focus trap, Esc closes (except destructive confirmations), labelled title, scrim |
| Drawers | Right side, 480 px desktop, full-screen mobile, focus trap |
| Notifications / toasts | Icon + title + text; `aria-live="polite"` (errors `assertive`) |
| Badges / status | Keep the existing **five-state taxonomy** (OK, Attention, Inactive by design, Unavailable, Not checked) with shape + text (existing `::before` shapes); add Guardrail category badges (§6.4) |
| Forms | Label above, help text, inline validation with icon + text, never colour only |
| Tooltips | On hover **and** focus; never the only place essential info lives |
| Empty states | Icon, one-sentence explanation, next step; distinguish "nothing yet", "not connected", "not available in this version" |
| Skeletons | Match final layout dimensions |

---

## Part 9 — Technical implementation strategy

**Recommendation: keep the existing stack** — vanilla ES modules, string templates with `esc`, hand-written CSS, the custom chart engine, the poller layer. Reasons: zero dependencies and no build step today **[V]**; installing a framework is not authorised; 22 browser test modules already target this DOM; the security posture (`esc`, allow-listed endpoints) is proven.

Concretely **[P]**:
1. **Tokens:** a new `tokens.css` (or a top section of `styles.css`) as the single source; delete the legacy layer only after every rule is migrated. Split `styles.css` by layer (tokens, base, components, pages, public) — still static files, no build.
2. **Components:** extend `components.js`/`format.js` into a small component kit (metric, card, table, drawer, modal, toast, tabs, skeleton) as pure template functions + tiny behaviour modules (focus trap, roving tabindex).
3. **Shell and routing:** keep hash routing; add a route table with `requiredRole` metadata (UI hint only — the server enforces) and an admin route prefix (`#admin/...`).
4. **Data:** reuse pollers; add derived view-models per screen (pure functions, unit-testable) that map backend fields to display states (available / unverified / unavailable / not checked).
5. **Charts:** restyle `chart.js`; add a small line/area renderer for the equity curve on the same canvas utilities (no library).
6. **Icons:** keep inline SVG; consolidate `ICONS` and `PUBLIC_ICON_PATHS` into one icon module with a consistent 24 px grid and 1.75 px stroke.
7. **Landing:** move the landing/auth templates out of `app.js` into `public/*.js` modules; remove the hard-coded credentials as part of real auth.
8. **Testing:** keep and update browser tests; add view-model unit tests; add an accessibility checklist test (focus order, labels, contrast tokens) using the existing harness.

---

## Part 10 — Backend integration and safety

- **Read-only by default.** Every trader screen consumes existing GET endpoints. The only existing writes the UI keeps are those already present: preferences, configuration (preference store, never enforced), manual trade logbook, reconciliation links (endpoint present; confirmation not activated), shadow scheduler toggle (admin), DQ-A workbench (admin, temporary journals only).
- **No new write path to trading behaviour.** The redesign adds no control that can change risk policy, cost terms, execution permission, scheduler state (except the existing audited admin toggle) or Gate A/Gate B. The kill switch, when built (live-trading plan W11), is a backend feature first; the UI only reflects and requests it.
- **Truthfulness rules (testable):** (1) unknown/unavailable never renders as zero or as a positive state; (2) agent states only from §6.3 sources; (3) execution shown exactly as `/status` reports; (4) preferences are labelled "Your preference — not enforced" wherever they differ from enforced policy; (5) every metric shows source and last-updated time.
- **Authorisation:** admin screens must not ship to production use until backend roles exist **[B]**. Until then the redesign may build the admin workspace behind the same local trust model, clearly labelled as such internally, and must not claim role separation.
- **Security:** remove the hard-coded demo credentials; real auth needs hashed passwords, server sessions or signed tokens, CSRF protection, rate limiting on sign-in, and secure cookie settings if ever served beyond loopback.

---

## Part 11 — Implementation roadmap **[P]**

| Phase | Scope | Exit criteria |
|---|---|---|
| 0 | Decisions D-UX-1…8; real authentication and roles designed (backend) | Owner approval |
| 1 Foundation & design system | Single token layer, typography scale, spacing, component kit, icon module | Token contrast verified; component gallery page (admin-only, local); no visual regressions in browser tests beyond intended |
| 2 Navigation & shell | New sidebar groups, top bar, profile/notification menus, admin workspace shell, route table | All existing page ids reachable (aliases); browser tests updated |
| 3 Trader dashboard | Part 6 sections A, B, D, F, G with honest states; C and E as honest placeholders where data is missing | Truthfulness rules tested |
| 4 Trader screens | Agent, Markets, Journal, Performance (journal-based), Guardrails, Settings | Each screen's data map implemented; vocabulary reviewed (no engineering terms in first view) |
| 5 Admin workspace | Move research/ops screens; restyle | Every former page available under admin; nothing duplicated |
| 6 Motion polish | Part 7 | Reduced-motion verified |
| 7 Responsive & accessibility | Breakpoints, keyboard, screen reader, contrast | WCAG 2.2 AA checks pass (Part 13) |
| 8 Integration & regression | Full suites on both interpreters; landing redesign; auth integration when available | Full regression clean under D1 |
| Public landing | Can run in parallel from Phase 1 | Content review: no unsupported claims |
| Backend (parallel, separate approvals) | Auth/roles; agent status stream; position monitoring; performance aggregates; notification acknowledge; kill switch | Each separately reviewed; none changes trading decisions |

---

## Part 12 — Risks and unresolved decisions

**Risks**
1. **No backend authorisation** — the main blocker for a genuine admin/trader split.
2. **Hard-coded credentials in client code** — security exposure; fix early.
3. **Data gaps** — positions, autonomous agent activity, realised performance and kill switch do not exist; the redesigned screens will be partly honest placeholders until the live-trading plan delivers them.
4. **Browser-test churn** — 22 modules assert current DOM; redesign must update them deliberately (never weaken).
5. **Over-promising** — a premium look can imply capability; copy review needed for every screen and the landing page.
6. **Inter font licensing/hosting** — self-hosting needs an asset decision.
7. **EdgeFlo visuals unverified** — this spec does not rely on them; if visual parity is wanted, the owner must supply screenshots or permit a browser-rendered review.

**Decisions for the owner**
- **D-UX-1:** approve building backend authentication and roles (and the role list) before the admin split ships.
- **D-UX-2:** trader navigation as in §4.2 (incl. moving Shadow Research and Decision Log to admin).
- **D-UX-3:** self-host Inter (font asset) or keep the system font stack.
- **D-UX-4:** drop the dormant light theme, or specify one later.
- **D-UX-5:** USC display: cents only, or cents with a USD equivalent.
- **D-UX-6:** may a trader trigger "Run analysis now", or admin only?
- **D-UX-7:** minimum trade count before performance metrics are shown (proposal: 20).
- **D-UX-8:** landing copy approval, including the risk disclosure text and what "Get started" leads to while sign-up is unavailable.

---

## Part 13 — Acceptance criteria

1. **Design system:** one token layer; no hard-coded colours outside tokens (lint by grep); minimum text 12 px; all text/background pairs ≥ 4.5:1 (≥ 3:1 for large text and UI glyphs).
2. **Truthfulness:** automated browser tests prove, for each dashboard section, that unavailable/unverified backend fields render as "—"/"Not available" with a reason and never as 0 or a positive state; agent state matches §6.3 for every mocked backend state; execution label equals `/status`.
3. **Safety:** no new endpoint or UI control alters risk policy, cost terms, execution permission or Gate A/B (diff review + tests that the endpoint allow-list is unchanged except approved auth routes).
4. **Roles (when D-UX-1 delivered):** every admin route returns 403 for a trader session (server tests); trader navigation contains no admin entries.
5. **Accessibility:** full keyboard operation (visible focus everywhere), labelled controls, focus trapped in modals/drawers, `aria-live` for status and toasts, no information by colour alone, `prefers-reduced-motion` disables decorative motion (tested).
6. **Responsive:** every screen usable at 360, 768, 1024, 1440 px without horizontal scrolling (except data tables with sticky first column).
7. **Performance:** first meaningful paint of the dashboard ≤ 1.5 s on the local backend; no poller overlap (existing guarantee retained).
8. **Landing:** all nine sections present; no testimonials, statistics, partnerships, regulatory claims or profit guarantees; risk disclosure in the footer; separate from the app; shares tokens.
9. **Regression:** full suites clean on Python 3.13 and 3.11 under the D1 policy; Ruff and `node --check` clean; browser tests updated, none deleted or weakened.
10. **Vocabulary:** an agreed glossary; no engineering identifiers (T6, R7, Phase 4, reason codes, fingerprints) in trader first views (checked by a test scanning trader templates).

---

## Part 14 — Revision 2026-12-09: screenshot findings, desktop-first direction and floating glass navbar

**Inputs:**
- Six EdgeFlo screenshots supplied by the owner: pricing, learning and mindset, smart trading platform, AI trading journal, guardrails, and the all-in-one hero with the broker strip.
- One mobile floating glass navbar reference (a third-party crypto app mock-up).
- The owner's 2026-12-09 decisions: desktop first; restructure inside `src/johanna/`; Python-native desktop shell evaluated first; real backend roles; the navbar built from the written specification.

Labels as before: **[O]** observed in the screenshots, **[P]** proposal.

### 14.1 EdgeFlo visual patterns observed [O] and their Johanna translation [P]

| Pattern | EdgeFlo (observed) | Johanna translation |
|---|---|---|
| Theme | Light lavender/white page, purple primary (`~#7B5CF0`), soft violet gradient washes behind heroes | **Inverted:** near-black `#090b09` page; a faint lime radial glow (≤ 6 % opacity) behind heroes instead of the violet wash; lime `#a3f000` replaces purple for primary actions only |
| Eyebrow badges | Small uppercase pill with a 1 px purple outline above every hero H1 ("GUARDRAILS", "AI TRADING JOURNAL") | Same structure: 12 px uppercase, 1 px lime outline at 40 % opacity, lime text, 999 px radius |
| Two-tone headline | H1 in near-black, with the second clause in a muted purple ("…built for **precise execution.**") | H1 in `--text`, with the emphasised clause in `--text-2` or a lime-to-pale-lime gradient. Use sparingly, one per section |
| Hero layout | Left: eyebrow, H1, paragraph, primary filled pill CTA plus secondary outlined pill CTA ("See How It Works →"), small reassurance line. Right: product screenshot in a large rounded frame with soft shadow, overlapping floating callout cards | Same composition. The right side shows a **clearly labelled illustration** of Johanna's own UI (not live data); callout cards carry real product concepts ("Risk Engine check", "Guardrail: daily loss allowance") with no numbers that imply results |
| Feature triplet under hero | Three icon-plus-title-plus-sentence items separated by a hairline | Adopt: icon in a 36 px rounded lime-tinted square |
| Problem cards | Four white cards, each with an icon tile, bold title and two-line description ("Too Much Information", "Emotional Trading Loops") | Adopt on dark surfaces (`--surface-2`, 16 px radius, no border, a 1 px top highlight) |
| Comparison cards | Two side-by-side cards, "Without X" with red ✗ and "With X" with purple ✓ | Adopt with honest copy only ("Without a Risk Engine / With Johanna's Risk Engine"); ✗ in `--danger`, ✓ in lime; icons plus text, never colour alone |
| Guardrail card | Compact card: trades used shown as dots (4/5), trading window with an "Open" chip, today's closed P&L with a progress bar between max loss and max profit, a red banner "Max daily loss reached. Trading paused." | A strong model for Johanna's **Guardrails summary**, but only with backend-confirmed values. Today Johanna exposes risk-per-trade and daily-risk policy, not trades-per-day or closed P&L (Part 6); unbacked rows show "Not available yet" |
| Journal | Calendar month grid with green/red day cells (trades, P&L), a day-detail side panel (win rate, average R, wins/losses, plan followed, guardrail violations), a monthly-summary bar chart and a weekly breakdown | Adopt for the Journal page **from journal records only**. Days without data stay neutral grey, never green or red |
| Trading screen | Chart centre; order panel right (buy/sell, entry, SL, TP, risk per trade, lots auto-calculated, R:R, cost breakdown, warnings such as "Spread is high"); open/pending/closed positions table below | Johanna has **no order entry** (execution disabled, `order_send` absent). Reuse only the *layout* for Markets: chart centre; a right panel showing "Johanna's assessment" (market state, strategy candidate, Risk Engine result, costs); positions table below once monitoring exists |
| Pricing | Two cards, "Most popular" badge, monthly/annual toggle | **Not applicable.** No pricing page or plan claims |
| Social proof | Broker logo strip with a count claim, and testimonials | **Excluded.** Johanna names only what it integrates with today (MT5, as research/read-only) |
| Typography | Geometric sans, heavy (≈ 700–800) tight-tracked H1s around 44–48 px, regular-weight grey body around 18 px | Inter (if self-hosted) 700 for display, −1 % tracking; body 16–18 px on the landing page, 14 px in the app |
| Radii and shadows | Large radii (≈ 16–24 px on cards, ≈ 28 px on section containers), very soft, wide, low-opacity shadows | Cards 16 px, section containers 24 px; on dark, use a 1 px inner highlight plus a soft black shadow instead of light-mode drop shadows |

### 14.2 Floating glass bottom navbar (supersedes the sidebar in Parts 4 and 8 for the desktop app)

**From the reference [O]:**
- A capsule floating above the bottom edge with about 12 px side inset and large radius.
- A translucent dark fill with blur and a thin light border.
- Four items, each an icon above a short label; the active item tinted in the accent with a soft glow behind its icon; inactive items light grey.

**Specification [P]:**

| Property | Value |
|---|---|
| Position | Fixed; horizontally centred; `bottom: 20px`; width fits its content (about 560–720 px with six items); never full width on desktop |
| Shape | Height 64 px; radius 999 px (capsule); internal padding 8 px |
| Surface | `background: rgba(16,19,15,0.62)`; `backdrop-filter: blur(20px) saturate(140%)`; border `1px solid rgba(255,255,255,0.08)`; top inner highlight `inset 0 1px 0 rgba(255,255,255,0.06)`; shadow `0 12px 40px rgba(0,0,0,0.55)` |
| Fallback | `@supports not (backdrop-filter: blur(1px))` uses `rgba(16,19,15,0.94)` (opaque enough to stay readable over charts) |
| Items | Six: **Dashboard, Markets, Agent, Positions, Journal, More**. Each is a 72 × 48 px hit target with a 22 px icon (1.75 px stroke) above a 12 px label |
| Active state | Lime icon and label; a sliding "pill" indicator behind the active item (`--accent-soft` fill plus a 1 px lime border at 30 %); soft lime glow `0 0 16px rgba(163,240,0,0.25)` behind the icon only |
| Indicator motion | The pill slides between items via `transform: translateX` over 240 ms `cubic-bezier(.2,.8,.2,1)`; instant under reduced motion |
| Hover / focus | Hover: icon and label to `--text`, background `rgba(255,255,255,0.04)`. Focus-visible: 2 px lime ring, offset 2 px. Tooltip with shortcut after 400 ms |
| Keyboard | `nav` landmark with `aria-label="Primary"`; each item a link with `aria-current="page"` when active; ←/→ move focus (roving tabindex); shortcuts Alt+1…Alt+6 |
| "More" | Opens an upward **glass sheet** anchored to the navbar (same surface, 20 px radius, max 420 px wide). Its sections are role-filtered by the server-provided session: Trader (Performance, Guardrails, Settings, Notifications) and, for administrators only, the "Admin workspace" group (Part 4.3 list). Esc and outside-click close it; focus returns to "More" |
| Content clearance | The main scroll container gets `padding-bottom: calc(64px + 20px + 24px)`. Charts size their canvas to the visible area above the navbar. Tables keep their last row reachable |
| Modals and drawers | Navbar sits beneath the scrim (lower `z-index`) and is `inert` while a modal or drawer is open; full-screen workflows hide it with a 160 ms fade |
| Window sizes | Width < 760 px: labels hide and items become 56 px icon-only with tooltips. Height < 600 px: the navbar docks (`bottom: 8px`, height 56). High-DPI: all sizes in CSS px, icons as SVG |
| Top bar (retained) | A slim top bar carries app identity, account and broker context, agent status pill, notifications and the profile menu. The navbar carries destinations only |

### 14.3 Changes to earlier parts

- **Part 4.2:** the five most-used trader destinations live in the navbar; Performance, Guardrails and Settings move into "More". Admin destinations appear only in "More" → "Admin workspace". Visibility is driven by the server session's role (a UI hint); the server enforces access.
- **Part 7:** the navbar indicator slide, "More" sheet open/close (200 ms rise and fade) and navbar fade for full-screen workflows join the animation table.
- **Part 8.3:** the desktop app has no persistent sidebar. Desktop test sizes are 1280×720, 1366×768, 1440×900, 1920×1080 and 2560×1440, plus smaller resizable windows. Mobile breakpoints are kept only as a future-companion consideration.
- **Part 9:** the shell is a desktop window (framework to be chosen after the Stage 1 evaluation; nothing installed). Folder restructuring happens inside `src/johanna/` per the owner's decisions: no top-level `data/` or `platform/` packages, and the root `data/` directory is never touched.

---
*No source code, tests, configuration, trading logic, schemas or infrastructure were changed in producing this specification. Implementation awaits the owner's review and explicit approval.*
