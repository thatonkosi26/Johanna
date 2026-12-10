# Johanna — outstanding work audit (snapshot, 2026-12-09)

**What this is:** a dated audit of everything still outstanding, compiled from the repository,
the roadmap, the ledger, the transformation report and the platform document.

**What it is not:** a source of truth. [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md) stays
authoritative. Where this audit and the roadmap differ, the roadmap wins, and this file should
be corrected.

**How it was made:** statuses were checked against code and tests where possible. "Evidence
missing" means no test or record was found that demonstrates the criterion; it does not mean
the criterion fails.

---

## 0. Summary

### Order of work (RD-16 and the RD-10 sequence)

| Step | Work | Section |
|---|---|---|
| 0 | Close the current cycle: final regression and report | §1 |
| 1 | Finish the authorised UI/UX redesign and restructure | §2 |
| 2 | Phase 7 independent reviews and acceptance decisions | §3 |
| 3 | Revisit RD-10 and MP-1 to MP-4 against the restructured code; confirm the sequence | §5 |
| 4 | The rest of the engine roadmap | §5 |

Independent reviews (§4) can run alongside steps 1 and 2.

### Counts

- **Phase 7:** 8 items not accepted (F6, G9R-I1, DQ-A, D1-5, D2, D14, D15, L6 Phase 7 as a
  whole).
- **Needing independent review:** 13 Claude-implemented items, none reviewed.
- **Redesign:** 6 of the 10 acceptance criteria lack evidence.
- **Owner decisions:** 11 open.
- **Externally blocked:** 2 items (D15 cost evidence, M15 history exports).

---

## 1. Close the current cycle (immediate)

| # | Item | Status | Owner |
|---|---|---|---|
| 1.1 | Clean full regression of the final tree: 3.13 and 3.11 non-browser, then the browser suite | **IN PROGRESS** (started after the username fix) | Claude |
| 1.2 | Fill in `JOHANNA_DESKTOP_TRANSFORMATION_REPORT_2026-12-09.md` §8 and §9 (still `FINAL_RESULTS_PLACEHOLDER` and `BROWSER_RESULTS_PLACEHOLDER`), including the earlier mid-run browser failures and their classification | Waiting on 1.1 | Claude |
| 1.3 | Republish the roadmap page from the updated `JOHANNA_ROADMAP.md` | Waiting on 1.1 | Claude |
| 1.4 | Restart the local backend so it loads today's later changes (username rule, default-deny, scheduler lock, exclusion report). The running process started at 16:41 | **Owner action.** Claude may not restart services | Owner |
| 1.5 | Review the uncommitted changes, then commit and push | **REQUIRES SEPARATE APPROVAL** (Git) | Owner |

**Static checks, 2026-12-09:**

- Ruff check and format are clean on `src` and `tests`.
- `node --check` is clean on every frontend module, and the ES-module imports resolve.
- No `order_send` exists in `src`. `COST_TERMS = CostTerms()` (empty). `gemini_enabled = false`
  in both TOML files.
- The protected root `data/` is unchanged.

---

## 2. Step 1: finish the authorised UI/UX redesign and restructure

The platform is implemented (all 11 feature areas, both workspaces, auth, modes, account
configuration and Gemini with mocks). "Finished" should mean the specification's acceptance
criteria (`plans/JOHANNA_COMPLETE_UI_UX_REDESIGN_SPECIFICATION.md` Part 13) are demonstrably met.

### 2.1 Specification acceptance criteria

| # | Criterion | Evidence found | Status |
|---|---|---|---|
| 1 | Design system: one token layer; no hard-coded colours outside tokens; text ≥ 12 px; contrast ≥ 4.5:1 | **159 hex colour literals outside `tokens.css`**: `base.css` 4, `components.css` 30, `pages.css` 55, `public.css` 58, `shell.css` 12. Inline hex in `public/landing.js`. No contrast test found | **Not met** (colours). Contrast: **evidence missing** |
| 2 | Truthfulness: unavailable fields show "—"/"Not available" with a reason, never 0 or a positive state | Many browser tests assert unavailable states (B7.2, redesign, workspace); no systematic per-section matrix | Partial evidence |
| 3 | Safety: no control alters risk policy, costs, execution permission or the live gates | Execution disabled; default-deny route table and tests; scheduler activation locked (RD-12) | Evidence present (review outstanding) |
| 4 | Roles: every admin route returns 403 to a trader; trader navigation has no admin entries | `test_auth_security` (admin-only list, default-deny), browser auth tests | Evidence present (review outstanding) |
| 5 | Accessibility: keyboard, labelled controls, focus trap, `aria-live`, no colour-only information, reduced motion | Focus trap and labels in code; no reduced-motion or keyboard-navigation browser test found | **Evidence missing** (partial in code) |
| 6 | Responsive: usable at 360, 768, 1024 and 1440 px without horizontal scrolling | Desktop 1600 px throughout; one 400 px mobile smoke test; one redesign viewport test | **Evidence missing** for the four widths |
| 7 | Performance: dashboard first meaningful paint ≤ 1.5 s; no poller overlap | Poller overlap guarded (existing); paint time not measured | **Evidence missing** |
| 8 | Landing: nine sections; no testimonials, statistics or guarantees; risk disclosure | Landing page exists; no test enumerating the content rules found | **Evidence missing** |
| 9 | Regression: full suites clean on 3.13 and 3.11; Ruff and `node --check` clean; browser tests not weakened | Static checks clean; final full run in progress (§1) | Pending §1 |
| 10 | Vocabulary: no engineering identifiers (T6, R7, Phase 4, reason codes, fingerprints) in trader first views, checked by a test | Only an operations-chip vocabulary test (`test_browser_b72`); no scan of trader templates | **Evidence missing** |

### 2.2 Other remaining redesign items

| Item | Status | Note |
|---|---|---|
| Move the 159 colour literals into tokens (criterion 1) | Not started | Mechanical; needs a visual check |
| Tests for contrast, reduced motion, keyboard path, the four widths, landing content and trader vocabulary (criteria 1, 5, 6, 8, 10) | Not started | Tests only; no behaviour change expected |
| Dashboard paint-time measurement (criterion 7) | Not started | — |
| Portfolio market overview (RD-7 UI) | **Deferred** (MP-3, RD-16) | Not part of step 1 |
| ML & Models and Backtesting & Replay admin pages | Show research state only, by design | Depend on engine work (§5) |
| Notification acknowledge; open-position monitoring | Inactive by design | Activation needs approval |
| News headlines | No headline provider; the page says so | Provider decision |
| Assessment-to-record matching | By symbol and time window, not a stored link | Stored link would need a journal change (v7, approval) |
| Percent on Performance | Relative to the current balance; not time-weighted | No balance history recorded |
| Desktop shell | Needs Edge; closing the window does not stop the backend | Alternatives need a dependency (roadmap §9.6) |
| Sign-in rate limiter | In memory; resets on restart | Persisting it is a small change |
| Restructure: independent architecture review (roadmap §17.1) | Outstanding | See §4 |

---

## 3. Step 2: Phase 7 reviews and acceptance decisions (agreed to follow the transformation)

None of these is accepted. Sources: ledger §4, §12 and §13; roadmap §6.1.

| Item | What it is | Status | Needed |
|---|---|---|---|
| F6 | `RISK_ENGINE_VERSION` 9: swap per rollover; no rounding up to the minimum volume | IMPLEMENTED — AWAITING ACCEPTANCE | Owner acceptance |
| G9R-I1 | Phase 4 compares the analysis identity with the request | IMPLEMENTED — AWAITING ACCEPTANCE (post-review fixes not re-reviewed) | Re-review of fixes; owner acceptance |
| DQ-A (L8) | Cost-evidence workbench, temporary journals only | IMPLEMENTED — AWAITING ACCEPTANCE | Owner acceptance |
| D1-5 | Browser-failure classifier fix | IMPLEMENTED — REQUIRES INDEPENDENT REVIEW (self-reviewed) | Independent review |
| D2 | P6.2b.8, .9, .10 and B7.2 reconciliation | IMPLEMENTED — AWAITING ACCEPTANCE | Owner acceptance |
| D14 | Source CSV hash `83f60789…4489` re-verified | Awaiting owner confirmation | Owner confirmation |
| D15 (L9) | Real cost evidence: commission, slippage bound, M15 holding period, Standard Cent confirmation | **BLOCKED** (external evidence) | Owner gathers evidence; approval through D16 |
| L6 | Phase 7 as a whole | NOT COMPLETE (D15) | D15 |
| L17 | Browser `ERR_NO_BUFFER_SPACE` / WebSocket intermittents | Handled by the D1 policy; not permanently resolved | Keep monitoring |
| L23 | TC-I3 journal evidence; trend diagnostics | "Probably deployed" by the 2026-12-06 restart; not verified file by file | Verification |

**Unchanged by this audit:** production `COST_TERMS` stays empty until D15 records are
approved, and Phase 6 (ML) stays deferred until Phase 7 is accepted.

---

## 4. Independent reviews outstanding (RD-4, RD-13)

No reviewer is appointed, and nothing below is marked reviewed.

| # | Item (implemented by Claude) | Critical area |
|---|---|---|
| 1 | Internal restructure (domains in `src/johanna/`) | Architecture |
| 2 | Desktop shell (Edge app mode launcher) | Architecture |
| 3 | Authentication, sessions, CSRF, RBAC, user management, audit | Security |
| 4 | **Default-deny authorisation** (RD-9) | Security |
| 5 | **Username rule change** (optional leading `@`; 2026-12-09) and the create-account dialog validation | Security, UX |
| 6 | **Scheduler activation lock** (RD-12) | Operational safety |
| 7 | **Instrument exclusion report** (RD-11) | Engine behaviour |
| 8 | Trader and Administrator workspaces (11 areas) | Product, UX |
| 9 | Operating modes, emergency stop, readiness | Execution safety |
| 10 | Account configuration (USC/ZAR, provenance, material changes) | Account calculations |
| 11 | Gemini Trading Intelligence and Assistant (mocks) | Gemini behaviour, privacy |
| 12 | RD-10 proposal (approved in principle) | Risk Engine and portfolio contract |
| 13 | D1-5 classifier fix (Phase 7) | Test policy |

**Also recommended for Gate B** (roadmap §10.1):

- an automatic cross-check of the route table against the dispatch tables;
- recording the actual username, not `user`, as the actor in the shadow-scheduler setting audit.

---

## 5. Engine and later roadmap work (after steps 1–2 unless stated)

| Item | Status | Dependencies and approvals |
|---|---|---|
| RD-10 per-instrument decision isolation (A1–A16) | Approved in principle; implementation **DEFERRED** | Steps 1–2, then revisit against the restructured code |
| MP-1 to MP-4 (observability, isolation tests, portfolio overview, instrument discovery) | **DEFERRED** (RD-16) | Confirm the sequence after steps 1–2. MP-4 read-only MT5 use needs approval (RD-15 currently forbids real-account access) |
| MP-5 to MP-7 (decision isolation, universe beyond four, scheduler, concurrency) | Not started | The four-member limit and universe growth each need a separate contract decision (RD-11) |
| WS6a scheduled M15 cycle, supervision and recovery (B1, B3) | Build authorised (RD-2); activation locked (RD-12) | Must use the RD-12 lock; activation REQUIRES SEPARATE APPROVAL |
| v7 journal migration (B2) | Staged | **REQUIRES SEPARATE APPROVAL** |
| Execution engine (design → simulated broker → dry-run executor) | **MISSING** | `order_send` REQUIRES SEPARATE APPROVAL to implement, and again to activate |
| Portfolio-level exposure limits; launch limits and circuit breakers | Partial | Gate E and F evidence |
| M15 historical pipeline and replay (L10–L12); replay for all four strategies | **BLOCKED** / not implemented | Export approvals; replay extension changes the coordinator fingerprint (approval) |
| D6 parameter research (BR1, RR3, LS1; L18) | Documents only | Registered empirical research; changes need approval |
| Phase 6 ML (roadmap §13) | DEFERRED | Phase 7 acceptance; M15 data; replay |
| RD-5 per-user risk preferences under Administrator hard limits | AUTHORISED — NOT STARTED | Part of WS5; Gate E |
| RD-6 ZAR conversion hierarchy and conversion records | Decided; not implemented | External FX provider deferred (RD-14); ZAR journal records need the CHECK migration (approval) |
| RD-3 Gemini evaluation budget proposal | Not prepared | First complete the mocked validation, context testing, failure handling and cost estimation |
| Monitoring, reconciliation and notifications activation (L21) | Inactive | Activation approval (D8) |
| H4 Option B context (L19) | DEFERRED | Scoped authorisation |
| Evaluation programme and Gates A–G; Dry-Run Readiness Gate; Live Execution Authorisation Gate | Not started | Reviewers; the above |

---

## 6. Owner decisions open

| # | Decision | Source |
|---|---|---|
| 1 | Argon2id dependency, or keep scrypt | Transformation report |
| 2 | Journal currency migration (allow ZAR journal records) | Transformation report; roadmap §11 |
| 3 | Real Gemini calls: the budget proposal comes first (RD-3) | RD-3 |
| 4 | Git commit and push of the reviewed changes | Standing restriction |
| 5 | Appoint independent reviewers | RD-4, RD-13 |
| 6 | Accept or reject F6, G9R-I1, DQ-A, D2; confirm D14 (in step 2) | Ledger |
| 7 | Legacy timestamps D9; void c2 intermediate D13 | Ledger L20 |
| 8 | Confirm the MP-1 to MP-4 sequence (after steps 1–2) | RD-16 |
| 9 | When to grow beyond three instruments and four cycle members | RD-11 |
| 10 | Approve the v7 migration when the scheduler work needs it | Roadmap §8.9 |
| 11 | News headline provider (or keep the calendar only) | Platform doc |

---

## 7. Externally blocked

| Item | Blocked on |
|---|---|
| D15 real cost evidence | Market-hours evidence from the owner, then approval through D16 |
| M15 history (L10) | Owner export approvals (D-EV-2, D-EV-3) |

---

## 8. Protected boundaries (unchanged)

The following stay unauthorised without separate approval:

- live orders, and implementing or activating `order_send`;
- connecting to the real account, including read-only access (RD-15);
- scheduler activation (RD-12) and autonomous execution;
- changing production `COST_TERMS`;
- journal migrations;
- deployment and service restarts;
- new dependencies;
- Git;
- modifying root `data/` or existing evidence;
- paid Gemini calls.
