# Trader-first UX redesign and administrator simplification: final report and acceptance checklist

Date: 2026-12-09.

**Status:** implemented and copied into the repository. Repository regression on 2026-12-09: Python 3.13 6,471 passed, 1 skipped; Python 3.11 6,471 passed, 1 skipped; browser 272 passed. **No part has been independently reviewed or accepted** (review R-7).

Companion: `2026-12-09_TRADER_FIRST_UX_AUDIT_AND_TARGET_IA.md` (audit, journeys, target structure).

**Screenshots:** before and after, both roles, all pages. They are in `docs/evidence/ux-redesign-2026-12-09/` (`before/` 38 images, `after/` 41 images, about 30 MB).

## 1. What changed for traders

**Navigation:**
- The bar shows Home · Opportunities · Positions · Markets · Journal · More.
- More contains Johanna, Performance, Risk Protection, Ask Johanna, Academy, Sanctuary and Settings.

**Home answers six questions in order:**
1. Is Johanna working? A status line plus the mode sentence.
2. Does anything need my attention? An attention list, or "Nothing needs your attention right now."
3. How is my account? Balance, equity, free margin, today's result, open positions.
4. Are there opportunities? The top three, in plain words. They are never shown as approved or executable.
5. What is open? Positions from the journal.
6. What is coming up? Markets and calendar.

**Plain language:**
- Engine codes are translated: `NO_TRADE` becomes "No trade"; `APPROVED_FOR_MANUAL_REVIEW` becomes "Passed the risk checks — for your review"; strategy ids become names.
- A shared module (`web/shared/plain.js`) does the translation.
- Engineering detail stays available to administrators, either in open disclosures or on administrator pages.

**Measured on trader first views** (visible text, the same synthetic data before and after):

| Page | Words before → after | Engineering terms before → after |
|---|---|---|
| Home (overview) | 578 → 213 | 6 → 0 |
| Chart | 731 → 177 | 43 → 0 |
| Johanna (agent) | 285 → 173 | 4 → 0 |
| Positions | 109 → 69 | 0 → 0 |
| Risk Protection | 205 → 217 | 2 → 0 |
| Opportunities | 93 → 118 | 1 → 0 |
| Journal, Ask Johanna, News, Settings | ≈ same | each → 0 after the last fixes (`no_snapshot` and `collectors_config` wording replaced) |
| Current Candidate (risk), Decision Log (signals) | 521 / 174 → not in the trader workspace | moved to the administrator workspace |

## 2. What changed for administrators

**Admin Dashboard** is organised by question, with what needs attention first:
- Needs attention (an unlettered summary at the top);
- A: platform status;
- B: trading engine;
- C: portfolio and risk;
- D: administration. The scheduler is always shown as **Locked** (RD-12);
- E: recent security events, with the audit-chain state.

The Home heading now uses the same heading block as every other page: the title "Home", with the greeting and Johanna's sentence underneath.

Each tile links to the detailed page, so nothing was removed (progressive disclosure).

**Operations** now holds:
- System & Safeguards;
- **Market Operations** (the former Overview, unchanged content);
- **How the Engine Works** (new);
- **Risk Proposals** (the former Current Candidate);
- Decision Log.

**How the Engine Works** has three diagrams:
- A: opportunity identification;
- B: decision processing, with the authority badges "Final risk authority", "Advisory only" and "Approved ≠ executable";
- C: multiple instruments, stating that processing is sequential today.

Diagram behaviour:
- Clicking a step shows its responsibility, input, output, what can block it, and a link.
- A simple and a detailed mode are available, and the ordered lists form a text equivalent.
- The page is labelled **"Architectural explanation, not a live trace"**. A step shows a state only when the backend reports it as a fact: market data live, execution disabled, ML not built, monitoring not active, the AI switch state, or the last cycle's decision.

## 3. Relocated, simplified, retained

| | Items |
|---|---|
| **Relocated** (trader → administrator) | Former Overview → Market Operations; Current Candidate → Risk Proposals; Decision Log |
| **Simplified** | Home, Opportunities, Chart (plain summary plus a "Technical analysis" disclosure), Johanna, Positions (journal table first; inactive monitoring in a disclosure), Risk Protection, Journal, Preferences, News |
| **Retained unchanged in behaviour** | Every page id and saved link (aliases added: `home`, `opportunities`, `johanna`, `protection`); RBAC (the backend is unchanged; traders get "Access denied" on administrator pages); Risk Engine, execution restrictions, journal |
| **Consistency fixes** | Page headings now match navigation labels (Risk Proposals, Trade Journal, Results by Setup, Ask Johanna, Home) |

## 4. Page-by-page acceptance checklist

✓ = met in the working copy (screenshot plus test). ○ = not verified by an automated test. None of these is accepted.

| Page | Role | Plain language | Truthful empty or unavailable state | No engineering terms in first view | Test |
|---|---|---|---|---|---|
| Home | Trader | ✓ | ✓ ("No market analysis yet", "No open positions", calendar disabled reason) | ✓ | `test_home_reads_only_and_never_evaluates_risk` (no write, no risk call) |
| Opportunities | Trader | ✓ | ✓ | ✓ | existing trading tests (updated headings) |
| Positions | Trader | ✓ | ✓ | ✓ | positions/b72 tests |
| Chart | Trader | ✓ | ✓ | ✓ (technical panel closed for traders) | analysis tests |
| Watchlist, Calendar | Trader | ✓ | ✓ | ✓ | smoke tests |
| News | Trader | ✓ | ✓ (headlines off with the reason) | ✓ | `test_news_feeds.py` |
| Journal, Notebook | Trader | ✓ | ✓ | ✓ | trades tests |
| Johanna | Trader | ✓ | ✓ | ✓ | agent tests |
| Performance, Results by Setup | Trader | ✓ | ✓ | ✓ | workspace tests |
| Risk Protection | Trader | ✓ | ✓ | ✓ | guardrails tests |
| Ask Johanna | Trader | ✓ | ✓ (disabled with the reason; starters; retry) | ✓ | `test_gemini_ai.py` |
| Preferences | Trader | ✓ | ✓ | ✓ (services detail in a disclosure) | settings tests |
| Admin Dashboard | Admin | ✓ | ✓ (Checking / Not live / Interrupted kept distinct) | n/a | `test_browser_admin_engine.py::test_admin_dashboard_areas_scheduler_locked_and_market_state_truthful` |
| How the Engine Works | Admin | ✓ | ✓ (no telemetry, so labelled architectural) | n/a | `test_browser_admin_engine.py::test_engine_flow_is_labelled_architectural_and_shows_only_reported_states` |
| Market Operations | Admin | technical by design | ✓ | n/a | former overview tests now point here |
| Risk Proposals, Decision Log | Admin | technical by design | ✓ | n/a | risk/signals tests |

**Accessibility:**
- Nodes and filters are buttons, labels and form controls.
- Details use `aria-expanded`, `aria-controls` and `aria-live="polite"`.
- Disclosures are native `<details>`.
- Design-system tests enforce text ≥ 12 px and AA contrast for text tokens (`tests/test_design_system.py`).
- Keyboard and focus browser tests (A-5) are still to be written.

## 5. Known limitations

- Time-zone names in Preferences show IANA underscores (for example `America/North_Dakota/Center`).
- Responsive checks: `tests/test_browser_responsive_widths.py` checks for no horizontal overflow at 360, 768, 1,024 and 1,440 px. It covers the landing page, sign-in, Home, Opportunities, Admin Dashboard and How the Engine Works. Other pages are covered only by the older checks at 400, 900 and 1,600 px.
- Before/after screenshots use synthetic data from the fake MT5 terminal and throwaway accounts.
