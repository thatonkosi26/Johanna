# Trader-first UX audit and target information architecture

**Date:** 2026-12-09. **Brief:** "Mandatory product UX workstream — trader-first Johanna redesign"
(owner, 2026-12-09), inside the master programme as WS-A. **Status:** audit complete; target IA
adopted; implementation in progress (register WS-A, items A-13 onwards).

**Method:** every page was rendered in a real browser as a Trader and as an Administrator
(temporary data, fake MT5 terminal, throwaway accounts; no production service, no real account).
The visible text of each page was captured and scanned for engineering vocabulary; full-page
screenshots were taken ("before" set, kept with the final report). Counts below come from that
capture.

---

## 1. Findings in one paragraph

The Trader workspace is a research console with a trading skin. The home page has **13 panels**
and answers none of the six trader questions directly: it opens with eight engineering status
tiles (`SCHEMA v6 registered`, `COSTTERMS`, `SCHEDULER`, `UNATTENDED OPERATION`, journal key
verified), then explains that the analysis was rejected under "rule R1" at "T5", with an
"H1 · RESEARCH ONLY" chip. Account and journal panels say "not loaded" and send the trader
elsewhere. The Chart page carries **70** engineering terms, Current Candidate **33**, the Decision
Log exposes journal schema and HMAC status, Positions describes endpoint activation, and Trading
explains Gemini "shadow-only annotations". The navigation has **13 trader sections / 22 pages**,
with research concepts (Current Candidate, Decision Log, Edge) at the same level as Positions.
The data honesty is excellent and must be kept; the presentation is the problem.

## 2. Trader page audit

Legend for the last column: **K** keep (polish), **S** simplify, **M** merge, **R** relocate to
Administrator, **P** remove from primary navigation (still reachable).

| Page | Trader purpose | Clear? | Trader language? | Next action obvious? | Excess technical detail / duplication | Decision |
|---|---|---|---|---|---|---|
| Overview | "How am I doing; what is Johanna doing; anything for me?" | No: 13 panels, system tiles first | No (schema, scheduler, cost terms, R1, T5, eligibility) | No | Status band, sessions, compact analysis, chart, watchlist, market info and calendar duplicate other pages | **Rebuild** as Home (§5) |
| Trading | See opportunities, decide on plans | Partly | Partly ("shadow-only annotations", "eligibility", raw states) | Only for admins | Gemini governance text | **S** → "Opportunities" |
| Chart | Read the market for one pair | Chart yes; analysis no | No (T0–T6 trace, R1, PROVISIONAL_UNVALIDATED, closure codes) | Yes (chart) | Full engine trace | **S**: chart + plain market summary; engine trace to Administrator |
| Watchlist | Prices | Yes | Yes | Yes | Market-information table duplicated on Home and Chart | **K** (merged under Markets) |
| Economic Calendar | Upcoming events | Yes | Yes | Yes | — | **K** |
| News | Headlines | Yes | Mostly (`no_snapshot` code leaks) | Yes | — | **S** (wording) |
| Agent | What Johanna is doing and why | Partly | No (R1, ELIGIBILITY, shadow, decision table) | Partly | Repeats the overview analysis and decision table | **S** → "Johanna" (status, mode, what it is doing, protections) |
| Current Candidate | Risk proposal for one strategy/timeframe | No | No (coordinator, contract, T6, research) | No | Strategy/timeframe selectors, coordinator detail | **R** (Administrator "Risk proposals"); traders see opportunities with plain risk facts |
| Decision Log | History of engine decisions | No | No (schema v6, HMAC, capture source, eligibility) | No | Journal internals | **R** (Administrator "Decision log", as the spec's D-UX-2 proposed) |
| Positions & Reconciliation | My open positions | No: explains inactive endpoints | No (endpoint, reconciliation, candidate match) | No | Two inactive-service panels | **S** → "Positions": open positions (logbook; broker sync status in one line) |
| Account & Instruments | Balance, equity, margin, instrument specs | Yes | Mostly (contract hash, validation codes) | Yes | Instrument specification detail | **S** (specs collapsed) |
| Trade History | Record and review trades | Yes | Mostly (schema v6 line) | Yes | Journal status line | **S** → "Journal" |
| Notebook | Notes and plans | Yes | Yes | Yes | — | **K** (under Journal) |
| Performance | Results from my journal | Yes | Yes | Yes | — | **K** |
| Edge | Results by setup | Yes | Yes | Yes | Overlaps Performance | **M** into Performance section |
| Guardrails | What protects me | Yes | Mostly (NO_TRADE, scheduler) | n/a | Lists "not implemented" rows prominently | **S** → "Risk protection" |
| Johanna Intelligence | Ask questions, briefing | Yes | Partly (research, NOT_APPROVED) | Yes | — | **S** (wording) |
| Sanctuary | Wellbeing routine | Yes | Yes | Yes | — | **K** (secondary) |
| Academy | Learn | Yes | Yes | Yes | — | **K** (secondary) |
| Workstation Preferences | Display settings | Yes | Yes | Yes | — | **K** (Settings) |
| Profile & Security | Password, name | Yes | Yes | Yes | — | **K** (Settings) |
| Account Configuration | Which broker account | Yes | Mostly | Yes | — | **K** (Settings) |

## 3. Administrator page audit

| Page | Administrator purpose | Assessment | Decision |
|---|---|---|---|
| Admin Dashboard | Is everything healthy; what needs me | Good security summary; **missing** engine status, instrument coverage, risk-control status and a single readiness-blocker list; status tiles are raw | **Rebuild** as an operational dashboard (§6) |
| User Management, Audit Log | Accounts and security trail | Clear | **K** |
| Strategies | Strategy evidence and parameters | Appropriate technical depth | **K** |
| Shadow Research, Costs & Evidence, Models & Replay | Research | Appropriate here | **K** (Research section) |
| Configuration (6 pages), AI & Intelligence | Policy and settings | Clear | **K** |
| System & Safeguards | Operations, readiness, modes | Dense but appropriate | **K** |
| *(new)* Market operations | The former Overview's engine detail (status band, sessions, compact engine analysis, decisions & risk, operational notices) | Relocated from the trader home | **New**, Operations section |
| *(relocated)* Risk proposals, Decision log | Engine diagnostics | Relocated from the trader workspace | Operations/Research |

## 4. Journey maps

### Trader (target)

| Moment | Question | Where it is answered |
|---|---|---|
| Opens Johanna | How is my account? Is Johanna running? Anything for me? | **Home**: account tiles, Johanna status line, "Needs your attention" |
| Market moves | Are there opportunities? | **Home** → *Opportunities*: ranked list in plain words, each with "View details" |
| Considering a trade | What exactly is the setup and what protects me? | Opportunity detail (direction, entry/stop/target where a plan exists, reward-to-risk, risk check result) → *Risk protection* |
| Has a position | How is it doing? | **Positions** |
| After trading | Record and reflect | **Journal** (trades, notebook) → **Performance** |
| Learning / wellbeing | — | Academy, Sanctuary, Intelligence (under "More") |
| Something blocks trading | Why, and what can I do? | Home attention strip: plain reason + who can resolve it (e.g. "Your administrator controls…") |

### Administrator (target)

| Moment | Question | Where |
|---|---|---|
| Daily check | Healthy? Engine running? Feeds? Instruments covered? Failures? Risk controls? Blockers? Users? | **Admin dashboard**: eight answer tiles, each linking to its section |
| Investigating | Why was there no trade? | Market operations, Decision log, Risk proposals, Strategies |
| Changing policy | — | Configuration, AI & Intelligence, Operating modes (System & Safeguards) |
| Security | — | Users, Audit log |
| Research | — | Shadow research, Costs & evidence, Models & replay |

## 5. Target Trader information architecture

**Primary navigation (floating bar, five destinations):** Home · Opportunities · Positions ·
Markets · Journal. **"More" sheet:** Johanna (agent status) · Performance · Risk protection ·
Intelligence · Academy · Sanctuary · Settings.

| Section | Pages |
|---|---|
| Home | Home |
| Johanna | Johanna (status, mode, what it is doing, how a decision is made) |
| Opportunities | Opportunities (former Trading) |
| Positions | Positions · Account |
| Markets | Chart · Watchlist · Economic calendar · News |
| Journal | Trade journal · Notebook |
| Performance | Performance · Edge |
| Risk protection | Risk protection (former Guardrails) |
| Intelligence | Intelligence |
| Wellbeing / Learning | Sanctuary · Academy |
| Settings | Preferences · Profile & security · Account configuration |

Relocated out of the Trader workspace: Current Candidate → Administrator "Risk proposals";
Decision Log → Administrator "Decision log"; the former overview's engine panels → Administrator
"Market operations". Old links are redirected (route aliases); the backend permissions are
unchanged where the data was already trader-readable, so nothing a trader could read becomes
hidden information they need — it is presented in plain words instead.

### Home (trader overview) hierarchy

1. Greeting + one-sentence Johanna status ("Johanna is watching 3 markets in Manual mode.
   Trading execution is unavailable in this version.").
2. **Needs your attention** (only when something needs attention): emergency stop, market data
   interruption, pending plans, account data unavailable — each with the action or who resolves it.
3. **Account** tiles: balance, equity, free margin, today's result (from closed journal trades),
   open positions — account currency shown; "—" with a reason when not available.
4. **Opportunities**: top three from the latest evaluation, in plain words, never shown as
   approved or executable; empty state explains when the next evaluation happens and who runs it.
5. **Positions**: open trades (journal) with direction, volume, stop and target.
6. **Markets**: compact watch of the supported pairs; next economic events.

### Vocabulary (Trader-facing)

| Internal | Trader-facing |
|---|---|
| Candidate / trade candidate | Trading opportunity |
| NO_TRADE | No trade |
| REVIEW_MANUAL | Ready for your review |
| Risk Engine REJECTED / restriction | Blocked by risk protection |
| Risk Engine UNVERIFIED | Risk check incomplete |
| Execution disabled / gateway | Trading execution unavailable in this version |
| Analysis rejected (rule Rn / Tn) | Analysis unavailable for this market (the reason in plain words) |
| M15/H1 data unavailable, stale | Market data temporarily unavailable |
| Research-only timeframe | For context only (not used for trading decisions) |
| Strategy evaluation | Market analysis |
| Shadow / research | (Administrator only) |
| Cost terms not configured | Trading costs not yet confirmed |
| Unattended operation not permitted | Automatic trading is not enabled |

Confidence or model scores are shown only where a validated assessment exists; none is invented.

## 6. Target Administrator dashboard

Eight answer tiles, each with a status, one plain sentence and a link: **Platform health**,
**Trading engine**, **Market data**, **Instrument coverage** (supported, analysed, excluded with
reasons), **Failures and alerts**, **Risk controls**, **Readiness blockers**, **Users and
configuration**. Below: recent security events and quick links to each administration section.
Technical tiles (schema, journal key, scheduler, cost terms) move into the relevant detail page.

## 7. What stays exactly as it is

Backend authority and data: Risk Engine final authority, backend RBAC, execution disabled,
scheduler lock, journal integrity, data provenance, "—"/"Not available" honesty, manual access to
every function in Manual mode. The redesign changes presentation and navigation only.
