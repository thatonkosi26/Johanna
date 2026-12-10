# Johanna — master programme register

**Programme:** Johanna Master Completion Programme (owner brief, 2026-12-09).
**Authority:** [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md) is the source of truth. This register
tracks *execution* of the programme against it: what is being done, in what order, by whom, on
what evidence. If they disagree, the roadmap wins and this register is corrected.
[`JOHANNA_OUTSTANDING_WORK_AUDIT_2026-12-09.md`](JOHANNA_OUTSTANDING_WORK_AUDIT_2026-12-09.md) is
a planning snapshot it supersedes.

**Status vocabulary:** the roadmap's (§ "Status vocabulary"), plus **IN PROGRESS** and
**BLOCKED ON OWNER / REVIEWER / EXTERNAL**. Nothing in this register is marked accepted or
independently reviewed by Claude (RD-4, RD-13).

**Who acts:** *Claude* (implementation, tests, documents, review packages); *Owner* (decisions,
acceptance, approvals, evidence only the owner holds); *Reviewer* (independent review; none is
appointed).

---

## 0. Governance baseline (programme §1)

| Check | Result (2026-12-09) |
|---|---|
| Latest documents read | Roadmap (RD-0 to RD-16), ledger reconciliation, transformation report, platform document, handover addendum, RD-10 proposal, redesign specification |
| Clean regression of the final tree | **Running.** Started 19:40; order 3.13 → 3.11 → browser. Outputs in the session scratchpad (`final3_313.txt`, `final3_311.txt`, `final3_browser.txt`). Results go into the transformation report §8–§9 |
| Code fingerprint of the tree under test | SHA-256 over 421 files in `src/`, `tests/`, `scripts/`, `pyproject.toml` (sorted path list, per-file SHA-256, then SHA-256 of the list): **`4b9f13d102c428c9…`** |
| Source changes since the regression began | **None.** Latest source modification 16:48 (username rule and its tests); regression started 19:40. Documentation only since then |
| Rule while it runs | No edits to `src/`, `tests/`, `scripts/` or `pyproject.toml` until all three stages finish, so the result certifies one tree |

### Audit reconciliation (corrections to the 2026-12-09 snapshot)

| Audit statement | Verified finding | Correction |
|---|---|---|
| Criterion 1: 159 colour literals outside tokens | Confirmed: hex literals in `base`, `components`, `pages`, `public`, `shell` CSS; one SVG stroke `#a3f000` in `public/landing.js`; 5 `rgba()` uses outside tokens | Unchanged |
| Criterion 1: text ≥ 12 px "contrast evidence missing" | **Also fails the size rule:** 7 × `font-size: 11px` and 1 × `10.5px` in the stylesheets. 130 sizes are hard-coded `12px` instead of `var(--fs-label)` | Criterion 1 fails on colour *and* size |
| Criterion 5: reduced motion "evidence missing" | `prefers-reduced-motion` blocks exist in `base`, `pages`, `public`, `workspace` CSS (none in `components`, `shell`); no test | Partial implementation; test missing |
| Criterion 8: landing nine sections | Landing has **eight** `<section>` elements (hero, triplet, problem, capabilities, how, one unnamed, safety, closing) | Recount against the specification in WS-A; may be a gap |
| Restructure status | Domains present: `backend`, `content`, `desktop`, `domain`, `execution`, `infrastructure`, `integrations`, `intelligence`, `persistence`, `research`, `risk`, `web` (`admin`, `trader`, `public`, `shared`, `styles`) | Restructure implemented; validation (import, layering, packaging) is a WS-A task |

---

## 1. Programme sequence

Dependency order. A stage starts when its inputs are met; stages are milestones of one programme,
not separate projects.

| Stage | Content | Entry condition | Gate it feeds |
|---|---|---|---|
| S0 | Governance baseline; final regression report | — | — |
| S1 | **WS-A** desktop completion (10 criteria with evidence); restructure validation | S0 regression finished | A |
| S2 | **WS-B** security and operational-safety validation; route/dispatch cross-check; audit actor | Can run with S1 | B |
| S3 | Review packages for every Claude-implemented item (WS-A, WS-B, RD-10, D1-5, Gemini) | S1, S2 code settled | A, B, D |
| S4 | **WS-C** Phase 7 reconciliation and review packages | S1 complete (RD-16) | Phase 7 closure |
| S5 | **WS-D** RD-10, then MP-1 → MP-7 | Phase 7 reviews complete (RD-16, RD-10); owner confirms MP sequence | F |
| S6 | **WS-E** remaining engine roadmap (designs now; implementation by dependency) | Per item, below | C, E, F |
| S7 | **WS-F** ML (gated on Phase 7 + M15 data + replay) and Gemini mocked completion | Per item | C, D |
| S8 | **WS-G** final validation and consolidated report | All implementable work done | All |

---

## 2. Workstream registers

Columns: **ID · item · status · depends on · who acts next · evidence · acceptance criterion.**

### WS-A — Desktop platform completion (S1)

| ID | Item | Status | Depends on | Next | Evidence | Acceptance criterion |
|---|---|---|---|---|---|---|
| A-1 | Single token layer: no colour literals outside `tokens.css`; no text < 12 px; contrast ≥ 4.5:1 for text tokens | IMPLEMENTED (working copy, not yet copied back) | S0 | Claude | `tests/test_design_system.py` (18 tests: no literals, sizes ≥ 12 px, defined tokens, `--text`/`--muted`/`--dim` ≥ 4.5:1 on every surface); `--dim` lightened to `#8a9084` | A test scans every stylesheet and module and finds no literal colours outside `tokens.css`, no size < 12 px; a contrast test computes every text/surface token pair |
| A-2 | Truthful unavailable states in all 11 areas | PARTIAL EVIDENCE | — | Claude | Existing B7.2, redesign, workspace browser tests | A matrix test: each area rendered with its sources unavailable shows "—"/"Not available" and a reason; never 0 or a positive state |
| A-3 | Safety: no control alters risk policy, costs, execution permission, live gates | EVIDENCE PRESENT | — | Reviewer | Default-deny tests; execution-disabled tests; RD-12 lock tests | Independent review |
| A-4 | Backend-enforced roles | EVIDENCE PRESENT | — | Reviewer | `test_auth_security` | Independent review |
| A-5 | Accessibility: keyboard, labels, focus trap, `aria-live`, no colour-only information, reduced motion | PARTIAL (code), NO TEST | S0 | Claude | — | Browser tests: keyboard path through sign-in, navigation and a dialog; every control has an accessible name; focus trapped in dialogs; live region present; reduced-motion disables transitions |
| A-6 | Responsive at 360, 768, 1024, 1440 px | NO TEST | S0 | Claude | One 400 px smoke test | Browser test at the four widths: no horizontal overflow on landing, sign-in, dashboard, one admin page |
| A-7 | Dashboard first meaningful paint ≤ 1.5 s; no poller overlap | NOT MEASURED | S0 | Claude | Poller overlap guard exists | Browser measurement recorded; poller-overlap test |
| A-8 | Landing: nine sections; no testimonials, statistics or guarantees; risk disclosure | NO TEST; section count to reconcile | S0 | Claude | — | Test enumerating sections and forbidden content; risk disclosure present |
| A-9 | Full regression, no weakened tests | DONE for tree `4b9f13d1…` (3.13 and 3.11: 6,389 passed, 1 skipped; browser: 261 passed). Working-copy regression pending | S0 | Claude | Transformation report §8–§9 | Both interpreters and browser clean; test count not lower than before |
| A-10 | No engineering identifiers in trader first views | NO TEST | S0 | Claude | Operations-chip test only | Browser scan of every trader first view against an identifier pattern list |
| A-11 | Restructure validation: imports, layering, packaging | NOT STARTED | S0 | Claude | Import checker; full suites | Layering test (web never imports backend internals; risk never imports web; etc.) |
| A-12 | Architecture review package | NOT STARTED | A-1…A-11 | Claude → Reviewer | — | Package complete; review itself by an appointed reviewer |

### WS-B — Security and operational safety (S2)

| ID | Item | Status | Next | Acceptance criterion |
|---|---|---|---|---|
| B-1 | Route table vs dispatch table cross-check, automated | IMPLEMENTED (working copy, not yet copied back): `tests/test_route_permission_crosscheck.py` (AST-derived; no unclassified route, no dead exact rule) | Reviewer (R-2) | A test derives every dispatched route from the API and fails if any route is unclassified or any classification is dead |
| B-2 | Actual username recorded in scheduler-setting audit (not `user`) | IMPLEMENTED (working copy, not yet copied back): every attempt (refused, invalid, failed, changed) is mirrored into the accounts security audit with the account. The journal row is unchanged (no migration). `tests/test_scheduler_setting_attribution.py` | Reviewer (R-2) | Test: an admin toggles the setting; the audit actor is that admin's username |
| B-3 | Sign-in rate limiter persistence: investigation and design | DESIGNED (`docs/plans/2026-12-09_B3_…`) and IMPLEMENTED (working copy, not yet copied back) as option B: replay from the existing audit, with no table and no migration. `tests/test_auth_limiter_persistence.py` (8) | Reviewer (R-2) | Design document; implementation needs owner approval if it adds persistent state |
| B-4 | Review packages: auth/sessions/CSRF/RBAC; default-deny; username rule; workspace separation; audit attribution; scheduler lock; emergency stop and modes; account configuration | NOT STARTED | Claude → Reviewer | Packages complete |
| B-5 | Argon2id or scrypt | **BLOCKED ON OWNER** (dependency) | Owner | Decision recorded |

### WS-C — Phase 7 closure (S4; after S1 per RD-16)

| ID | Item | Status | Next |
|---|---|---|---|
| C-1 | F6 | IMPLEMENTED — AWAITING ACCEPTANCE | Claude: verify + package → Owner |
| C-2 | G9R-I1 (post-review fixes) | IMPLEMENTED — AWAITING ACCEPTANCE | Claude: package → Reviewer → Owner |
| C-3 | DQ-A | IMPLEMENTED — AWAITING ACCEPTANCE | Claude → Owner |
| C-4 | D1-5 | REQUIRES INDEPENDENT REVIEW | Claude → Reviewer |
| C-5 | D2 | IMPLEMENTED — AWAITING ACCEPTANCE | Claude → Owner |
| C-6 | D14 | **BLOCKED ON OWNER** (confirmation; never fabricated) | Owner |
| C-7 | D15 | **BLOCKED — EXTERNAL** (real cost evidence) | Owner |
| C-8 | L6 Phase 7 overall | NOT COMPLETE (C-7) | — |
| C-9 | L17, L23 monitoring and verification | OPEN | Claude: L23 file-by-file verification |

### WS-D — Multi-instrument engine (S5)

| ID | Item | Status | Gate on start |
|---|---|---|---|
| D-1 | RD-10 decision isolation (A1–A16; versions 1→2) | APPROVED IN PRINCIPLE — DEFERRED | S1 done **and** Phase 7 reviews complete (needs Reviewer and Owner) |
| D-2 | MP-1 … MP-4 | DEFERRED (RD-16) | Owner confirms sequence after S1 and S4 |
| D-3 | MP-5 … MP-7 | NOT STARTED | D-1, D-2; universe growth needs a contract decision (RD-11) |

### WS-E — Remaining engine roadmap (S6)

| ID | Item | Status | Can proceed now? |
|---|---|---|---|
| E-1 | M15 historical acquisition preparation and data-quality validation | BLOCKED (exports need owner approval) | Preparation and validators with synthetic data: yes |
| E-2 | M15 replay infrastructure; four-strategy replay | NOT IMPLEMENTED for all four | Infrastructure with synthetic data: yes. Real replay: needs E-1. Coordinator fingerprint change: approval |
| E-3 | Strategy parameter research (BR1, RR3, LS1) | DOCUMENTS ONLY | Needs E-2 on real data |
| E-4 | Portfolio exposure limits; launch limits; circuit breakers | PARTIAL | Design: yes |
| E-5 | Scheduled M15 cycle design and recovery (RD-2) | Build authorised; activation locked | Design and build with the RD-12 lock: yes. v7 for durability: approval |
| E-6 | Execution architecture; simulated broker; dry-run executor design | MISSING | Design: yes. `order_send`: separate approval |
| E-7 | Monitoring and reconciliation design | Modules exist, inactive | Design: yes. Activation: approval |
| E-8 | RD-5 per-user risk preferences under Administrator hard limits | AUTHORISED — NOT STARTED | Design first; storage location decision (workspace store, not the journal) |
| E-9 | RD-6 ZAR conversion hierarchy and provenance | Decided, not implemented | Broker-sourced path with synthetic tests: yes. External provider: deferred (RD-14). ZAR journal records: migration approval |
| E-10 | Evaluation programme and Gates A–G evidence | NOT STARTED | Gate evidence packs as work completes |

### WS-F — ML and Gemini (S7)

| ID | Item | Status | Gate |
|---|---|---|---|
| F-1 | ML candidate-quality model (shadow-only) | DEFERRED | Phase 7 acceptance, M15 data, valid replay, verified labels and costs |
| F-2 | Gemini mocked validation, context, response validation, failures, audit, privacy tests | IMPLEMENTED (mocks). Assistant personality (`assistant-prompt-2026.12.2`), starter questions, retry and news context added (working copy, not yet copied back). Enablement steps: `docs/plans/2026-12-09_JOHANNA_ASSISTANT_ENABLEMENT.md` | Owner (key, gate, restart) |
| F-3 | Gemini budget proposal (RD-3) | NOT PREPARED | After F-2 |
| F-4 | Provider abstraction independent of Gemini; disabling Gemini leaves strategies, ML, Risk Engine, manual functions working | To verify by test | Claude |

### WS-G — Final validation (S8)

Run the checks listed in the programme §8 and produce the consolidated report. Not started.

---

## 3. Independent review register (RD-4, RD-13)

No reviewer appointed. Expertise required in brackets.

| # | Item | Package | Reviewer |
|---|---|---|---|
| R-1 | Restructure and desktop shell [software architecture] | A-12 | Unappointed |
| R-2 | Authentication, sessions, CSRF, RBAC [application security] | B-4 | Unappointed |
| R-3 | Default-deny (RD-9) [application security] | B-4 | Unappointed |
| R-4 | Username rule (2026-12-09) [application security, UX] | B-4 | Unappointed |
| R-5 | Scheduler activation lock (RD-12) [operational safety] | B-4 | Unappointed |
| R-6 | Instrument exclusion report (RD-11) [trading-engine design] | B-4 | Unappointed |
| R-7 | Trader and Administrator workspaces [product, UX, accessibility] | A-12 | Unappointed |
| R-8 | Operating modes and emergency stop [execution safety] | B-4 | Unappointed |
| R-9 | Account configuration [account and risk calculations] | B-4 | Unappointed |
| R-10 | Gemini Trading Intelligence and Assistant [LLM safety, privacy] | F-2 | Unappointed |
| R-11 | RD-10 proposal and later implementation [Risk Engine, portfolio contracts] | D-1 | Unappointed |
| R-12 | D1-5 classifier fix [test engineering] | C-4 | Unappointed |
| R-13 | G9R-I1 post-review fixes [Risk Engine] | C-2 | Unappointed |

---

## 4. Decision register (open owner decisions)

Recorded decisions stay in the roadmap §23 (RD-0 … RD-16). Open decisions:

| # | Decision | Blocks |
|---|---|---|
| OD-1 | Argon2id dependency, or keep scrypt | B-5, Gate B |
| OD-2 | Journal currency migration (ZAR records) | E-9 completion |
| OD-3 | Real Gemini budget (after the RD-3 proposal) | Gate D |
| OD-4 | Appoint independent reviewers | §3, every gate |
| OD-5 | Phase 7 acceptance of F6, G9R-I1, DQ-A, D2 | WS-C, WS-D |
| OD-6 | D14 confirmation | WS-C |
| OD-7 | D9 legacy timestamps; D13 c2 intermediate | Ledger L20 |
| OD-8 | MP-1 to MP-4 sequence | D-2 |
| OD-9 | Universe beyond three instruments / four members | D-3 |
| OD-10 | v7 journal migration | E-5 durability, Gate F |
| OD-11 | News sources: authorise any of `fed-press`, `ecb-press`, `boe-news`, `boj-whatsnew`; set `news_enabled` and restart (`docs/plans/2026-12-09_NEWS_SOURCES_INTEGRATION_PLAN.md`) | Headlines |
| OD-12 | M15 history export approvals (D-EV-2, D-EV-3) | E-1, E-2, E-3, F-1 |
| OD-13 | Git commit and push | Delivery |
| OD-14 | Maximum drawdown / overall loss limit: threshold, reference and reset (Risk Engine RE-1) | Risk Engine completion |
| OD-15 | Circuit breaker triggers (RE-2) | Risk Engine completion |
| OD-16 | M15 holding-period policy (never invented; research specification exists) | Swap cost, any approval |
| OD-17 | Enable concurrent member analysis after RD-10 (flag; per-member deadline value) | Concurrency |

---

## 5. Protected boundaries (programme §10; unchanged)

Not crossed without separate explicit approval: live orders; implementing or activating
`order_send`; any connection to the real Exness account, including read-only; scheduler
activation; autonomous execution; production `COST_TERMS` changes; journal migrations; deployment
or service restarts; new dependencies; Git operations; modifying root `data/` or existing
evidence; paid Gemini calls; owner-approved historical exports.

---

## 6. Progress log

| Date | Entry |
|---|---|
| 2026-12-09 | Register created. Governance baseline recorded; final regression running on the frozen tree `4b9f13d1…`. Audit reconciled (§0). |
| 2026-12-09 (evening) | Final regression of `4b9f13d1…` clean on both interpreters and in the browser. Working copy (not yet in the repository):
- trader-first UX (Home, Opportunities, Positions, Markets, Journal; plain language);
- administrator dashboard areas A–E;
- "How the Engine Works" diagrams (architectural explanation, real states only);
- News adapter (off; per-source authorisation);
- Assistant improvements;
- A-1 tokens;
- B-1, B-2, B-3;
- Risk Engine adversarial matrix (28 tests).

New documents in `docs/plans/`: News plan, Assistant enablement, concurrency hazards and design, Risk Engine audit and review package. Nothing reviewed or accepted. |

**2026-12-09, later the same day (copy-back):**

- The working copy was copied into the repository and verified (49 files changed, 13 added, 1 removed; then 5 follow-up fixes).
- Follow-up fixes:
  - the Admin Dashboard no longer reads the broker account;
  - the unreachable `home` alias was removed;
  - Home uses the standard heading.
- Repository regression: Python 3.13 6,471 passed, 1 skipped; Python 3.11 6,471 passed, 1 skipped; browser 272 passed.
- Screenshots were saved to `docs/evidence/ux-redesign-2026-12-09/`.
- The owner authorised the "real-account manual trading through Johanna" workstream (milestones A–G). Development is authorised; activation is not. A plan is to follow in `docs/plans/`.
- Nothing has been reviewed or accepted. No Git operations were performed.
