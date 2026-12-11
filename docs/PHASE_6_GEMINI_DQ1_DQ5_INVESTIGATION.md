# Gemini Context Intelligence: DQ-1 to DQ-5 Investigation

**Date:** 5 December 2026 · **Status:** investigation only. **Nothing here is approved, and no implementation is authorised.**

**Authoritative design:** `docs/PHASE_6_GEMINI_IMPLEMENTATION_DESIGN.md`, cited below as "design". This report does not modify it.

**Labels:**
- **[V]** verified in code (path:lines);
- **[P]** proposed;
- **[A]** assumption;
- **[PV]** provider fact, partially verified;
- **[UPV]** provider fact, unverified;
- **[AP]** requires your explicit approval.

**Preserved decisions:** §22 (U-3: approved candidates only) and §24 (DQ-6 to DQ-9: Design C; G1-G4; persistence-before-use; `CONTEXT_STORE_UNAVAILABLE`; event selection and provenance; size measures; evaluation skeleton and claim limits; the no-call pilot as plan inclusion only; the production-migration exclusion). Nothing here reopens them. Under U-3 (a), every Gemini target is an M15 opportunity classified `ACTIONABLE` (RE `APPROVED_FOR_MANUAL_REVIEW`, bound and consistent).

---

## 1. Executive summary

| DQ | Verdict | Recommendation in one line |
|---|---|---|
| DQ-1: veto and fallback | **READY FOR USER DECISION** | Adopt design §9.3 unchanged: a `VETO` rejects only that opportunity; no re-selection within a member; the existing resolver semantics across members. Reuse of late, expired or stale assessments is already forbidden (§24 item 2) |
| DQ-2: numeric values | **PARTIALLY RESOLVED** | Approve the code-anchored and structural values as provisional (timeout, retry, backoff, margin, deadline formula, field limits, attempt cap). Defer the per-cycle budget, the circuit breaker, usage caps and the full-body limit to stage 2 or later evidence. One **gap** found: no per-cycle deadline is defined |
| DQ-3: calendar-restricted candidates | **READY FOR USER DECISION** | **ENFORCE: do not call** when the deterministic calendar has restricted the candidate. (This reverses the earlier "yes" in design §17; the call cannot make the candidate more permissive and only spends quota and lock time.) **SHADOW: assess**, for research on agreement with the calendar, when a snapshot exists |
| DQ-4: shadow visibility | **READY FOR USER DECISION** | Smallest safe initial scope: **research store only**, plus aggregate operational status. No per-assessment content in the API response or the UI. This changes design §4.3 and §8.1, which currently put `context_shadow` in the response |
| DQ-5: retention | **PARTIALLY RESOLVED** | Principles are ready for decision: keep everything per evaluation segment; delete whole files only, explicitly; no automatic deletion; no raw bodies. **Durations are blocked** by the DQ-9 observation period (H, N and the period are unresolved). Key finding: append-only triggers make row-level deletion impossible **by design** |

---

## 2. DQ-1: veto and fallback policy

### 2.1 Verified resolver behaviour [V]

- **Row state** (`final_decision._resolve`, `src/johanna/final_decision.py:222-276`):
  - non-actionable rows are `NO_TRADE`;
  - for actionable rows, `_restrictions` (`:75-143`) collects the codes;
  - any `NON_TEMPORARY` code (`{"UNRESOLVED_CONFLICT", "PROPOSAL_EXPIRED"}`, `:59`) gives `REJECT`;
  - any other code gives `WAIT` (unknown codes fail closed to `WAIT` with `UNRECOGNISED_RESTRICTION`, `:249-261`);
  - otherwise `REVIEW_MANUAL`, subject to `_review_guard` (`:146-167`) and `re_consistency_from_view`.
- **Cycle state** (`:277-306`): if any row is `REVIEW_MANUAL`, the **best rank group still reviewable** is presented (ties together). Otherwise `WAIT` if any row is `WAIT`, then `REJECT` if any row is `REJECT`, else `NO_TRADE`.
- **Links** (`opportunities.link_opportunities`, `src/johanna/opportunities.py:420-493`):
  - links are computed **before** any restriction, from the `actionable` flags;
  - an `actionable_conflict` (opposite-direction actionable records on one symbol) adds `UNRESOLVED_CONFLICT` (non-temporary) to **both** sides (`final_decision.py:110-121`).
- **At most one actionable M15 record per symbol:**
  - members are unique per (pair, timeframe) (`opportunities.validate_members`, `:135-169`);
  - only the coordinator-preferred strategy receives an RE assessment (`decision_cycle.py:432-443`);
  - only an approved M15 record is `ACTIONABLE` (`opportunities.py:386-417`);
  - so a duplicate group or an overlap can contain **at most one** actionable record.
- **Ranking** (`opportunities.rank_key`/`rank`, `:603-643`): only actionable records are ranked, by exposure tier, net ratio, gross ratio and cautions; equal keys tie.

### 2.2 Effect of each outcome (ENFORCE; design §8.1, §9.3) [P, based on the verified mechanics]

| Outcome | Mapped code (proposed) | Code class | Row effect | Can it raise permission? |
|---|---|---|---|---|
| `ALLOW_REVIEW` (valid, bound) | none (it satisfies the extra guard condition) | — | The row stays as the existing logic decides; `REVIEW_MANUAL` still requires every existing condition | **No**: a necessary condition, never sufficient |
| `DELAY` | `CONTEXT_DELAY` | temporary | `WAIT` | No |
| `VETO` | `CONTEXT_VETO` | **non-temporary** | `REJECT` | No |
| `INSUFFICIENT_DATA` | `CONTEXT_INSUFFICIENT_DATA` | temporary | `WAIT` | No |
| `UNAVAILABLE` (any failure, including `CONTEXT_STORE_UNAVAILABLE`, `CONTEXT_PERSISTENCE_FAILED`) | `CONTEXT_UNAVAILABLE` | temporary | `WAIT` | No |
| Missing for a target | `CONTEXT_NOT_ASSESSED` | temporary | `WAIT` (the guard also withholds) | No |

Until the codes are added to `TEMPORARY` and `NON_TEMPORARY` (stage 5 specification, U-12), they would still fail closed to `WAIT` [V: `:249-261`].

### 2.3 Questions

- **Only the candidate, or the whole cycle?** Three options:
  - **(i) Candidate only** (design §9.3): consistent with U-6 ("must not affect unrelated candidates") and with how calendar restrictions already behave.
  - **(ii) Cycle-wide veto:** would let one pair's context block an independently approved, independently assessed pair. It needs new resolver logic and contradicts U-6. **Not recommended.**
  - **(iii) Within-member fallback:** re-coordination plus a second RE call. Forbidden by the fixed decisions (no within-member fallback or second RE call caused by Gemini; design I-3, I-8). **Rejected.**
- **Can a different independently assessed candidate still be considered?** **Yes, across members only**, through the unchanged resolver. That candidate must have its own coordinator preference, its own RE approval, its own calendar assessment, its own valid and bound `ALLOW_REVIEW`, and pass the review guard. Nothing is inherited.
- **Duplicates, overlaps and conflicts [V reasoning from §2.1]:**
  - **Duplicates:** at most one actionable record per duplicate group, so a veto cannot pass to a sibling (siblings are not actionable).
  - **Overlaps:** H1, H4 and D1 records are never actionable, so a vetoed M15 record cannot be replaced by a research-timeframe record.
  - **Conflicts:** `actionable_conflict` is computed before restrictions. A `VETO` on one side **does not dissolve** the conflict, so the other side keeps `UNRESOLVED_CONFLICT` → `REJECT`. **A veto can never "resolve" a conflict and release the opposite candidate.** This is monotonic and safe; it should be stated in the stage 5 specification.
  - **Ties:** if a tied top group contains a vetoed record, the remaining tied records are still presented (`ids` are filtered against `review_ids`, `:282-284`). That is existing behaviour.
- **Reuse of late, expired or stale assessments:** **resolved by existing approval** (§24 item 2; design §23.2.2 element 8). They are never reused. `CONTEXT_LATE` → `WAIT`, and the resolver's fresh-clock expiry gives `PROPOSAL_EXPIRED` → `REJECT` [V: `final_decision.py:127, 163`].
- **SHADOW separation:** **resolved by existing design and approvals.** SHADOW runs after resolution, identity and recording (design §4.3). It never writes into `opportunity_set` or `final_decision`. Its records go only to the Design C store (§24 item 1). Under DQ-4's recommendation, they are not even in the response.

### 2.4 Recommendation [P] [AP]

Adopt **design §9.3 unchanged**, with three clarifications:
1. A `VETO` gives `CONTEXT_VETO` (non-temporary) → `REJECT` for **that opportunity only**.
2. A `VETO` never removes an `UNRESOLVED_CONFLICT` from the opposite side.
3. Cross-member presentation continues only through the unchanged resolver, for opportunities that independently pass every check, including their own `ALLOW_REVIEW`.

ENFORCE itself remains unauthorised (stage 9).

---

## 3. DQ-2: numeric inventory

**Code anchors [V]:**
- calendar adapter timeout `10.0` s (`src/johanna/adapters/economic_calendar.py:392`);
- Twelve Data `timeout=10.0`, `max_retries=2`, `backoff_seconds=0.5`, sleep `backoff × 2**attempt` (`adapters/twelve_data.py:200-202, 260, 268`);
- FRED `max_retries=2` (`adapters/fred.py:76`);
- replay store `_IDEMPOTENCY_CAPACITY = 64` (`decision_cycle.py:65`);
- calendar windows 30 and 15 min, maximum age 6 h (`event_risk.py:37-44`);
- a cycle has 1-4 members (`opportunities.py:135-169`);
- the M15 proposal is valid until candle `as_of` + 15 min (`risk_engine.py:1405-1417`);
- **the frontend's cycle POST has no client timeout** (`web/modules/decision_cycle.js:60-63`, a plain `fetch`);
- **there is no circuit-breaker precedent anywhere in `src/johanna`** (searched).

| # | Value | Current proposal (design) | Evidence or rationale | From code or config? | Needs | Recommendation |
|---|---|---|---|---|---|---|
| 1 | Per-attempt timeout | 10 s (§10) | Matches the calendar and Twelve Data adapters [V] | Anchor only | Provider latency [UPV]; measured p95 at stage 8 | **10 s, provisional**; review against measured latency |
| 2 | Retries | ≤ 1, transient only (§10) | Existing adapters allow 2 [V], but Gemini runs inside the cycle lock and a ≤ 15 min validity window | Partly | — | **1, provisional** |
| 3 | Backoff | 0.5 s × 2^attempt (§10) | Same formula as Twelve Data [V] | Yes (pattern) | — | **0.5 s before the single retry, provisional**; a 429 retries only if `Retry-After` fits the deadline (§10) |
| 4 | Safety margin before `valid_until` | 60 s (§10) | M15 validity ≤ 15 min [V]; it covers the call, resolution and display. Not empirical | No | Stage 8 latency | **60 s, provisional** |
| 5 | Per-target deadline | min(timeout × (retries + 1) + backoff, `valid_until` − now − margin) (§10) | Structural | Yes (formula) | — | **Approve the formula** (≤ 20.5 s with 1-3) |
| 6 | **Per-cycle context budget** | **Not defined (gap)** | Up to 4 targets: worst case ≈ 4 × 20.5 s ≈ 82 s inside the cycle lock if calls are sequential; the UI POST has no timeout [V] | No | Sequential vs parallel decision; stage 2 rate limits; measured latency | **Defer the value [AP]. Approve the rule now:** a per-cycle budget exists; targets that cannot start within it get `UNAVAILABLE` (`CONTEXT_DEADLINE`) → `WAIT` (ENFORCE) or are recorded (SHADOW) |
| 7 | Circuit breaker | 3 consecutive failures; 15 min open; 1 trial (§10) | No code precedent [V]; arbitrary | No | Stage 2 error model; stage 8 failure rates | **Keep provisional; defer approval** until stage 2 |
| 8 | Attempt cap per key | "small" (§23.2.2; provisional per §24) | A key lives at most one M15 candle (≤ 15 min) because the candidate identity includes `as_of_utc`; retries ≤ 1 within a cycle | Derived | — | **≤ 2 attempts per key per mode, provisional** (bounds quota per candidate) |
| 9 | Payload byte limit | 12,288 UTF-8 bytes (provisional, §24) | 20 events at the field caps plus the fixed fields | No | No-call pilot: would-be sizes | **Keep provisional**; confirm with the pilot |
| 10 | Full request-body limit | Deferred (§24) | Prompt and schema sizes plus provider limits unknown | No | Stage 2 (U-9) | **Defer** (already decided) |
| 11 | Maximum selected events | 20 (provisional, §24) | — | No | Pilot | **Keep provisional** |
| 12 | Event time window | ±12 h (provisional, §24) | — | No | Pilot | **Keep provisional** |
| 13 | Assessment validity (cache) | Until `valid_until` − margin (§23.2.2 element 8, approved) | Structural | Yes | — | **Resolved by existing approval**; its value follows #4 |
| 14 | In-memory cache capacity | Unspecified | Precedent: 64 cycle results [V] | Anchor | — | **64 entries, provisional** (the store, not the cache, provides durability) |
| 15 | Provider calls per candidate | Implied by #8 | — | Derived | — | **≤ 2 per key per mode** (from #8) |
| 16 | Provider calls per cycle | ≤ 4 targets (§10) | ≤ 4 actionable M15 records (one per pair) [V] | Yes | — | **≤ 4 targets × ≤ 2 attempts = ≤ 8 calls, also bounded by #6** |
| 17 | Daily and per-minute usage caps | "Below verified quotas" (§10, §11.2) | Free-tier quotas are shown only in AI Studio [PV]; values unverified [UPV] | No | **U-8 (stage 2)** | **Defer the values.** Approve the rule: caps strictly below verified quotas, with a stated headroom fraction **[AP]** fixed at stage 2 |
| 18 | Request field limits | `candidate_ref` ≤ 128; reason codes ≤ 20 × 64; cautions ≤ 10 × 200; name ≤ 120; values ≤ 32 (§6.2, §23.3.2) | Structural sanity bounds | Yes | — | **Approve as provisional schema limits** |
| 19 | Response field limits | reason codes ≤ 5; cited refs ≤ 10; explanation display ≤ 600 chars (§7.1) | Structural | Yes | Output token limits [UPV] | **Approve as provisional**; re-check at stage 2 |
| 20 | Evaluation numerics | ±2 h calendar density; 95 % interval; ≥ 10,000 permutations; clustering tolerance; H; N (§23.4) | DQ-9 | — | Phase 7 and the pilot | **Out of DQ-2 scope:** governed by §24 item 6 (H, N and tolerance deferred) |

**Gap to note:** the per-cycle budget (#6) is missing from the design, and the frontend waits indefinitely. A slow provider would hold the single cycle lock (`decision_cycle.py:344, 369`) for up to about 82 s.

---

## 4. DQ-3: calendar-restricted candidates

### 4.1 Findings [V]

- Every calendar restriction code is **temporary** (`final_decision.py:45-58`), so a calendar-restricted actionable row is `WAIT`.
- In ENFORCE, Gemini outcomes add restrictions only:
  - `ALLOW_REVIEW` adds nothing: the row stays `WAIT`, and **Gemini can never override a calendar `WAIT`** (lower-only resolver; design §8.3, §12);
  - `DELAY`, `INSUFFICIENT_DATA` and `UNAVAILABLE` leave it at `WAIT`;
  - `VETO` changes `WAIT` → `REJECT`.
- **What does `WAIT` → `REJECT` change?** Every cycle is resolved from scratch, with no previous state as an input (`final_decision.py:60-66`, `TRANSITION_RULES`). So a `REJECT` in this cycle does not carry over. The practical effect is a different label for this cycle, plus a cycle state of `REJECT` instead of `WAIT` when no other row is `WAIT`.
- **Cost:** a call spends quota (§3 #17) and up to about 20.5 s of cycle-lock time (§3 #5), to change a label that has no lasting effect.
- **Information overlap:** the restricting event is the same calendar data the request carries (design §12: without news, Gemini sees essentially the calendar).
- **The earlier proposal** (design §17 DQ-3: "yes, when usable, for consistent evaluation") justified the call by **evaluation**. Evaluation is SHADOW's purpose, not ENFORCE's.

### 4.2 Recommendation [P] [AP]

- **ENFORCE:** **no provider call** for a target whose calendar assessment contains **any** restriction (`o["calendar"].restrictions` non-empty). It is recorded as `not_called` with reason `CALENDAR_RESTRICTED`, and **no** Gemini restriction code is added (the row is already `WAIT` by the calendar). Fail closed: if a calendar assessment were missing, the existing `CALENDAR_NOT_ASSESSED` applies, and the review guard's `ALLOW_REVIEW` requirement still withholds `REVIEW_MANUAL`.
- **SHADOW:** **assess** calendar-restricted U-3 targets when a calendar snapshot exists and parses (status `usable`, `stale` or `coverage_incomplete`, flagged per DQ-8). This serves the research question on agreement with the deterministic filter (design §14 H2; §23.4.1 #14). **Skip** when the calendar is `unavailable` or `malformed` (no reliable input): recorded as `not_called` with the calendar code. The daily caps apply.
- **Calendar restrictions remain authoritative in both modes.** This is not a reopening of any approved decision; it settles the open DQ-3.

---

## 5. DQ-4: shadow visibility

### 5.1 Verified facts [V]

- `GET /api/decision/cycle` returns `{"status", "last"}`, where `last` is the most recent result object (`api.py:753-756`).
- `POST` returns the full result (`api.py:766-774`).
- The frontend renders named keys only (`web/modules/decision_cycle.js:116-166`) and escapes text with `esc()` (for example `:143`).
- The server binds to `127.0.0.1` by default (`config.py:20, 97`), but this can be overridden by `JOHANNA_SERVER_HOST`. Authentication on the API was **not inspected** here.
- Design §4.3 and §8.1 currently specify `{**result, "context_shadow": shadow}` in the response.

### 5.2 Comparison

| Criterion | **(a) Research store only** (+ aggregate status) | **(b) Read-only API exposure** | **(c) Frontend display** |
|---|---|---|---|
| Risk of confusion with an authoritative decision | **Lowest**: nothing appears next to the decision | Medium: an extra key beside `final_decision`; any API consumer may misread it | **Highest**: a model opinion rendered beside `REVIEW_MANUAL`/`WAIT` |
| Security and privacy | Smallest surface: the content stays in a local file | Model free text (`explanation`) leaves the process; local-only by default, overridable | As (b), plus untrusted model text in the DOM (escaping exists [V], but it is a new surface) |
| Auditability | Complete (Design C) | Unchanged (the store is still authoritative) | Unchanged |
| Effect on decisions | None | None if kept out of `self._results` (design §4.3) | None, but labelling must be perfect |
| Operational complexity | Lowest: no API or UI change | API contract and tests | Browser harness tests, labels, layout |
| Usefulness to the researcher | Needs an offline reader (a separate, later item) | Immediate | Immediate |

### 5.3 Recommendation [P] [AP]

**Initial scope: (a) research store only.**
- No `context_shadow` key in `POST` or `GET` results, and nothing in `self._results` or `self.last`.
- **Aggregate operational status only** in `DecisionCycleService.status()`: mode, store state (including `CONTEXT_STORE_UNAVAILABLE`), calls today versus cap, and circuit state. Design §11.2 already proposed reporting these counters.
- Inspection of shadow records happens through a later, separately approved **offline read-only report** over the Design C store.
- (b) and (c) need a separate later decision, after the evaluation design is in use, with explicit "research only: did not affect the decision" labelling.

**Consequence:** if approved, design §4.3 steps 2 and 5, §8.1 "Result exposure" and §15 "Frontend" must be amended (documentation only). This is a **change to the current design text**, not to any §24 decision.

---

## 6. DQ-5: retention

### 6.1 Findings

- **[V] Append-only means no row deletion.** The design's append-only triggers (the v7 pattern, carried over to Design C by the §13 banner) refuse `DELETE`. **Row-level retention is impossible by design.** Deletion can therefore only be **whole-file**, or an explicitly approved, audited maintenance operation. The former is consistent with Design C's own file.
- **[V] Existing retention precedent** (`src/johanna/backups.py:1-25`; `journal_store.py:70, 1575-1580`):
  - nothing is automatic, and there is no schedule;
  - pruning is explicit, a dry run by default, and re-validates before deleting;
  - pre-migration recovery points are never pruned;
  - `DAILY_RETENTION = 7` applies to routine backup pairs only.
- **Content sensitivity [P per design §6.1 and §24]:**
  - requests contain public instrument, strategy labels and calendar data only;
  - the store additionally holds `evaluation_levels` (entry, SL, TP prices, local only) and identifiers;
  - no account data or credentials;
  - raw HTTP bodies and headers are **never stored** (design §13.4, carried over).
  - Provider-side retention of submitted content is **outside Johanna's control** and governed by the provider's terms ([PV], U-10).
- **Storage growth (illustrative only, not a proposal):** ≤ 12 KB of payload plus a bounded response per attempt. At a hypothetical 100 attempts per day, that is about 1.5 MB per day before indexes. Actual volume is bounded by the U-8 caps and is far lower while eligibility is zero (§22).
- **Reproducibility and audit:**
  - the stored request is the **only** point-in-time record of the calendar values used (the weekly cache is overwritten [V], design §23.3.1);
  - removing requests, failures or `INCOMPLETE` attempts before the evaluation is reported would make the results unverifiable and would bias the availability metrics;
  - prompt texts are versioned in the repository (by `prompt_version`), not in the store.
- **No legal retention requirement is asserted or assumed.** The purpose is educational research.

### 6.2 Recommended principles [P] [AP]

1. **Segment files:** each pre-registered evaluation segment (and the no-call pilot) uses its own Design C store file. Retention is decided per file.
2. **Retain everything within a segment** (requests, validated responses, normalised assessments, failures, `INCOMPLETE` attempts, model and prompt identity, provenance, eligibility and outcome labels) **at least** until that segment's evaluation report has been completed and you have reviewed it.
3. **Never store raw provider bodies or headers.** Never store credentials or account data.
4. **Deletion is whole-file only:**
   - by an explicit operator action, after your approval;
   - with a dry-run listing first;
   - covering any backup copies of that file;
   - **never automatic, and never row-level.**
5. **Aggregate evaluation reports** (no request content) may be kept indefinitely as documentation.
6. **Durations:** none proposed. They depend on the DQ-9 observation period and H and N, which are deferred (§24 item 6). A concrete period should be set when the protocol is pre-registered (U-11).

---

## 7. Dependencies and sequencing

| Item | Depends on | Note |
|---|---|---|
| DQ-1 | U-12 (stage 5 specification) for implementation | The decision can be taken now |
| DQ-2 #6, #7, #17, #10 | U-8, U-9 (stage 2); stage 8 latency and failure data | Rules now, values later |
| DQ-2 #9, #11, #12 | No-call pilot | Already provisional (§24) |
| DQ-3 | None for the decision; stage 5 for ENFORCE wording | — |
| DQ-4 | None for the decision; amending design §4.3 and §8.1 follows | An offline reader is a later item |
| DQ-5 durations | DQ-9 period, H and N (Phase 7, pilot); U-11 | Principles now |

**Suggested order:**
1. DQ-1, DQ-3 and DQ-4 decisions.
2. DQ-2 provisional values and rules.
3. DQ-5 principles.
4. Design-document amendments (separate task).
5. Stage 2 values (DQ-2 #6, #7, #10, #17).
6. Pilot-dependent values.
7. DQ-5 durations at pre-registration.

---

## 8. Risks and unresolved questions

- **Per-cycle latency:** the per-cycle budget is undefined (DQ-2 #6), and the UI has no request timeout. A slow provider holds the cycle lock.
- **DQ-3 ENFORCE reversal:** design §17 recorded "yes" as the proposal. Adopting "no" must be reflected in the design text so the documents don't contradict each other.
- **DQ-4 restricted visibility:** research inspection depends on an offline reader that doesn't exist yet. Until it exists, results are visible only by direct inspection of the store.
- **Circuit-breaker values** have no code precedent or provider evidence.
- **Usage caps** cannot be set before U-8. Until then, stage 8 cannot start (already the case).
- **Append-only versus deletion:** any future need for selective deletion (for example, a privacy request) would need a separately approved maintenance procedure, because the triggers forbid it.
- **API authentication** was not inspected. If `JOHANNA_SERVER_HOST` exposes the API beyond localhost, this matters for DQ-4 options (b) and (c).

---

## 9. Proposed decision register (proposed wording; not approved)

| DQ | Verdict | Proposed approval wording |
|---|---|---|
| DQ-1 | READY FOR USER DECISION | "Adopt design §9.3 unchanged as the veto and fallback policy: `VETO` → `CONTEXT_VETO` (non-temporary) → `REJECT` for that opportunity only; no re-coordination, re-selection or second RE call within a member; cross-member presentation only through the unchanged resolver, for opportunities that independently pass every check including their own bound `ALLOW_REVIEW`; a `VETO` never removes an `UNRESOLVED_CONFLICT`. Design only; ENFORCE remains unauthorised." |
| DQ-2 | PARTIALLY RESOLVED | "Approve as provisional: per-attempt timeout 10 s; 1 retry for transient failures; 0.5 s backoff; 60 s safety margin; the per-target deadline formula; ≤ 2 attempts per key per mode; ≤ 4 targets per cycle; in-memory cache 64 entries; the request and response field limits of §3 #18-#19. Approve the rules (values deferred): a per-cycle context budget with `CONTEXT_DEADLINE` for targets that cannot start; usage caps strictly below verified quotas with a headroom fraction fixed at stage 2. Defer: the per-cycle budget value, the circuit-breaker values and the usage-cap values (stage 2 or later evidence). Payload, event count and window remain as provisional under §24." |
| DQ-3 | READY FOR USER DECISION | "ENFORCE: no provider call for a target with any deterministic calendar restriction; record `not_called` (`CALENDAR_RESTRICTED`) without adding a Gemini restriction. SHADOW: assess calendar-restricted U-3 targets when a calendar snapshot exists and parses (flagged), and skip when the calendar is unavailable or malformed. Calendar restrictions remain authoritative; Gemini can never override a calendar `WAIT`. This supersedes the earlier DQ-3 proposal in design §17." |
| DQ-4 | READY FOR USER DECISION | "Initial SHADOW visibility is the research store only: no `context_shadow` in API responses, `self._results` or `self.last`; only aggregate operational status (mode, store state, calls today versus cap, circuit state) in the cycle service status. Per-assessment API or UI exposure, and an offline read-only report, need separate later approval. Design §4.3, §8.1 and §15 to be amended accordingly (documentation only)." |
| DQ-5 | PARTIALLY RESOLVED | "Approve the retention principles of §6.2: one Design C file per evaluation segment and per pilot; retain all records of a segment at least until its evaluation report is completed and reviewed; never store raw provider bodies, headers, credentials or account data; deletion only whole-file, explicit, after approval, dry-run first, including backups, never automatic or row-level; aggregate reports may be kept indefinitely. Durations deferred to pre-registration (U-11), after DQ-9 H, N and period are set." |

---

## 10. Verification statement

**Inspected (read only):**
- `src/johanna/final_decision.py` (`_restrictions`, `_review_guard`, `_resolve`, `TEMPORARY`, `NON_TEMPORARY`, `TRANSITION_RULES`);
- `src/johanna/opportunities.py` (`link_opportunities`, `rank_key`, `rank`, `validate_members`, `classify_opportunity`);
- `src/johanna/decision_cycle.py` (lock, `_IDEMPOTENCY_CAPACITY`, `_member`);
- `src/johanna/api.py` (`_decision_cycle`);
- `src/johanna/config.py` (server host, `gemini_enabled`);
- `src/johanna/web/modules/decision_cycle.js` (POST, rendering) and `web/modules/state.js` (timeouts);
- `src/johanna/adapters/economic_calendar.py`, `adapters/twelve_data.py`, `adapters/fred.py` (timeouts, retries, backoff);
- `src/johanna/event_risk.py` (windows, maximum age);
- `src/johanna/risk_engine.py` (proposal validity);
- `src/johanna/backups.py` and `journal_store.py` (retention precedent);
- `docs/PHASE_6_GEMINI_IMPLEMENTATION_DESIGN.md` (§4, §8-§13, §16-§17, §21-§24).

**Changed:** this file only, `docs/PHASE_6_GEMINI_DQ1_DQ5_INVESTIGATION.md`, which is new. The main design document was **not** modified.

**Not done:** no source, test, configuration, database or runtime change; no Design C database created; no migration; no Gemini or other provider call; no credential access; no MT5 or broker connection; no Git command.

**DQ-1 TO DQ-5 INVESTIGATION COMPLETE — AWAITING USER DECISIONS — NO IMPLEMENTATION AUTHORISED.**
