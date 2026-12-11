# Gemini Context Intelligence Workstream — Implementation Design Specification

**Date:** 5 December 2026 · **Status:** design only. **Nothing is implemented, and no implementation is authorised.**
Approving this document does not authorise implementation, API use, billing, production migration, shadow mode or enforce mode (§16).
**Independent review:** 5 December 2026. Material corrections have been applied in place, and the review record is in §20. Statements the review corrected are marked **(review)**.
**U-3 decision:** RESOLVED on 5 December 2026: **Option (a), approved candidates only** (§5.2, §22).
**DQ-6 to DQ-9 decisions:** recorded on 5 December 2026 as **design decisions and plan inclusion only** (§24). Design C replaces the staged v8 storage design. No implementation, database creation or migration is authorised.
**DQ-1 to DQ-5 decisions:** recorded on 5 December 2026 as **design decisions only** (§25).

**Basis:** `docs/PHASE_6_GEMINI_INVESTIGATION.md`: the investigation (§1-§19), Addendum A (§20-§25) and Addendum B (§26-§31). The file names keep the historical "PHASE_6" prefix, but this is a **separate Gemini Context Intelligence workstream**. Roadmap Phase 6 remains ML and time-series validation (U-1).

**Labels used throughout:**

| Label | Meaning |
|---|---|
| **[V]** | Verified current behaviour: read in the repository for this specification (path, function, lines) |
| **[P]** | Proposed future behaviour (this design) |
| **[A]** | Assumption that must be checked before implementation |
| **[PV]** | Provider fact verified on 5 Dec 2026 but time-sensitive; **re-verify** before implementation |
| **[UPV]** | Provider fact **not verified** |
| **[AP]** | Decision requiring your explicit approval |

---

## 1. Purpose and scope

This document specifies how a Gemini contextual assessment could be added to Johanna without weakening any accepted R4/R5 behaviour, so that it can be reviewed before any implementation is considered. It defines:
- the verified execution order and the exact integration points;
- eligibility, request and response contracts;
- the OFF, SHADOW and ENFORCE modes and the veto/fallback policy;
- failure handling, privacy, security and cost controls;
- a journal proposal for temporary databases;
- a prospective evaluation framework;
- a test strategy, staged approval gates and the outstanding decisions.

**Out of scope:**
- implementation of any kind;
- tests, configuration, schema or frontend changes;
- API calls, credentials or billing;
- selection of a news provider (U-5, deferred);
- an ML meta-model, which does not exist [V] (investigation §1 item 2).

---

## 2. Existing architecture and verified execution order

### 2.1 Traced path [V]

All references are to `src/johanna/` unless stated otherwise; the paths were traced for this specification.

| # | Stage | Function (file:lines) | Verified behaviour |
|---|---|---|---|
| 1 | **Request and member validation** | `BackendAPI._decision_cycle` (`api.py:745-773`); route `api.py:48, 266-267`. `DecisionCycleService.run` (`decision_cycle.py:364-394`) → `validate_members` (`opportunities.py:135-169`) | `POST {"members": [...]}`: 1-4 members, unique `(pair, timeframe)` after normalisation; invalid → `CycleRequestError` → HTTP 400; nothing is truncated. `GET` returns status and the last result without evaluating. One cycle at a time (`self._lock`, `decision_cycle.py:344, 369`). Unexpected exception → safe `NO_TRADE` with `CYCLE_EVALUATION_FAILED` (`decision_cycle.py:373-394`). |
| 2 | **Market analysis** | `DecisionCycleService._member` (`decision_cycle.py:407-443`) → `MarketAnalysisService.analyse` (`market_analysis.py:121-151`), called at `decision_cycle.py:410` | Single-flight per `(symbol, timeframe)`; failure → member `incomplete` (`decision_cycle.py:411-413`). M15 envelopes carry H4 context (`HTF_CONTEXT = {"M15": "H4"}`, `market_analysis.py:65`). |
| 3 | **Strategy evaluation** | `_strategies` (`market_analysis.py:468-476`) → `evaluate_strategies(...)` | Four-strategy suite, plus a coordination computed in the envelope. The cycle does **not** trust that coordination. |
| 4 | **Coordination and preferred selection** | `coordinate(suite)` recomputed at `decision_cycle.py:424`; `strategy_coordination.coordinate` (`strategy_coordination.py:370-590`); `RANKING_CRITERIA` (`:310-315`) | Ranks qualified strategies (meets minimum, estimated ratio, cautions). **Exactly one `preferred`, or none**: below minimum → `BELOW_ESTIMATED_MINIMUM` (`:540-554`); a full tie → `CANDIDATES_TIED`, no preference (`:556-569`); otherwise `preferred = top` and every other strategy is `deferred` (`:570-588`). |
| 5 | **RE proposal and evaluation** | `decision_cycle.py:430-442` → `RiskService.assess(..., strategy_id=preferred)` (`risk_service.py:91-119`, `_evaluate` `:121-175`) → `plan_trade`/`finalise` (`risk_engine.py`) | Runs **after** selection, **only** when the final state is `CANDIDATE_FOR_PHASE4_REVIEW` and a preferred strategy exists. **One candidate per member at most.** The engine recomputes the coordination and refuses unauthorised candidates (version 7 notes, `risk_engine.py:100-120`). Status is derived (`_Result.status`, `risk_engine.py:408-415`): any rejection → `REJECTED`; any unverified check → `UNVERIFIED`; else `APPROVED_FOR_MANUAL_REVIEW`. Each unverified item has an `area` from `MANDATORY_AREAS` (`risk_engine.py:141-149, 395-406`). An RE exception → `re: None` and `re_error` (candidate-only). |
| — | Cycle inputs | `cycle_id(rows)` (`decision_cycle.py:472`; `opportunities.py:171-186`); `_exposure()` (`:473`, `:445-462`); `calendar.snapshot()` (`:474-476`, `:121-150`); `resolved_at` (`:477`) | One exposure sample and one calendar snapshot per cycle. `resolved_at` is read **before** the opportunity set is built. |
| — | Opportunity set | `build_opportunity_set` (`decision_cycle.py:478-480`; `opportunities.py:645-711`) | Per complete member, `member_opportunities` (`opportunities.py:312-383`) creates a record for **every** qualified, non-defective strategy. Only the preferred one carries the RE view (`_re_view`, `:287-309`). `classify_opportunity` (`:386-417`): only a consistent, bound RE approval on **M15** is `ACTIONABLE`. Exposure correlation, links (duplicates, overlaps, conflicts) and ranking of ACTIONABLE opportunities (`rank`, `:603-643`) follow. |
| 6 | **Calendar restrictions** | `assess_calendar` (`decision_cycle.py:481-485`; `event_risk.py:252-283`) | Runs **after** the RE and classification, **only for `actionable` opportunities** (`event_risk.py:263-267`). Restrictions are attached as `o["calendar"]`. |
| 7 | **Final-decision resolution** | `resolve(oset, calendar, instant=resolved_at)` (`decision_cycle.py:486`; `final_decision.py:187-219`, `_resolve` `:222-349`) | **Per opportunity**, then **per cycle**. Each ACTIONABLE opportunity's restrictions (`_restrictions`, `:75-143`) give `REJECT` (non-temporary), `WAIT` (temporary or unrecognised) or `REVIEW_MANUAL` after `_review_guard` (`:146-167`). Non-actionable opportunities → `NO_TRADE`. Cycle state: any `REVIEW_MANUAL` → present the best rank group that is still reviewable (`:277-298`); else `WAIT`; else `REJECT`; else `NO_TRADE` (`:299-306`). |
| — | Identity and replay | `outcome_cycle_id` (`decision_cycle.py:487-488`; `opportunities.py:189-219`); replay check (`decision_cycle.py:489-494`) | The identity covers the decision-relevant outcome (state, reason codes, presented ids, per-opportunity classification, RE status, state and restriction codes, validity, exposure status, M15 completeness). An identical id returns the stored result as `idempotent_replay`. **(review)** The replay store `self._results` is an in-memory `OrderedDict` capped at 64 entries (`decision_cycle.py:65, 345, 524-527`). It is **process-local**: it is lost on restart, and the oldest entries are evicted. Every request re-runs the analyses, the RE, the exposure sample and the calendar snapshot **before** the replay check (`decision_cycle.py:471-494`). |
| 8 | **Journal persistence** | `DecisionCycleService._record` (`decision_cycle.py:396-405`) → `DecisionCycleJournal.record` (`:191-317`) | Writes `opportunity_cycle` (the **whole opportunity set**), `opportunity_cycle_observation`, one `opportunity_record` per opportunity (including candidate-only ones), `exposure_assessment`, `calendar_restriction`, `final_decision`, `decision_transition` and an audit row. Idempotent per `cycle_id`. **Production journal is v6, so the v7 tables are absent and the status is `not_installed`** (`:163-178, 196-197`): **no decision cycle is journalled in production today.** Journal errors are reported, never raised (`:396-405`). |
| 9 | **API response and frontend** | `api.py:768` returns the result; `web/modules/decision_cycle.js` (POST at `:60`; `resultMarkup` `:116-149`; `combinedDecisionMarkup` `:151-166`) | Renders state, explanation, reasons, agreement, research context, opportunities, ranking, links, four strategy decisions per member, exposure, calendar, journal status and execution `DISABLED`. |

### 2.2 Verified flow diagram [V]

```
POST /api/decision/cycle ─► run(): validate_members ─► lock
  for each member (_member):
      analyse(symbol, tf) ─► suite ─► coordinate(suite) ─► preferred? (≤1)
                                                    └─ yes ─► RiskService.assess(preferred)  ◄── RE: once per member, here
  cycle_id ─► exposure sample ─► calendar snapshot ─► resolved_at
  build_opportunity_set  (classification · exposure · links · rank of ACTIONABLE)
  assess_calendar        (ACTIONABLE only)
  resolve                (per opportunity ─► per cycle)
  outcome_cycle_id ─► replay? ─► journal.record (v7; not_installed in production) ─► response
```

### 2.3 Answers to the required questions [V]

| Question | Answer |
|---|---|
| Does the RE run before or after candidate selection? | **After.** The coordinator selects; the RE assesses only the selection (`decision_cycle.py:424-442`). |
| One candidate or several per member? | **At most one** (the preferred). Others are recorded as candidate-only with the coordinator's reason (`opportunities.py:365-371`). |
| Calendar before or after the RE? | **After** the RE and after classification, ACTIONABLE only. |
| Final decision per opportunity, member or cycle? | Per **opportunity** (row state), aggregated into one per-**cycle** state with a `presented` list. There is no per-member state. |
| Can a rejected candidate cause a lower-ranked one to be considered? | **Within a member: no.** Deferred strategies are never RE-assessed in that cycle, and there is no re-coordination. **Across members: yes, but only among opportunities already independently assessed.** If the best-ranked ACTIONABLE opportunity is restricted, the resolver presents the best rank group still `REVIEW_MANUAL`. Each such opportunity belongs to a different member (a different pair, since one M15 member per pair is allowed) and has its own RE result and calendar assessment. |
| Does the journal record every intermediate outcome? | **When v7 is installed: most of them.** It records the whole opportunity set (member rows with coordinator state, preferred strategy and the four strategy decisions; every opportunity with its classification and reasons; the RE *summary view*, not the full RE result), calendar restrictions, the final decision and the transition. **Production: nothing**, because v7 is not installed. |
| Can a Gemini insertion be OFF-mode neutral? | **Yes.** An optional dependency defaulting to `None`, checked before any work, leaves every existing call and value unchanged (§4). |

### 2.4 Differences from the investigation report

The following points were checked against the code.
- **Insertion point:** the investigation's enforce-mode insertion point (between `assess_calendar` and `resolve`) is **confirmed**.
- **Shadow placement:** Addendum A §22.2 item 2 already corrected the original idea of storing shadow results inside the opportunity set; this specification adopts that correction.
- **New finding: no production journalling of cycles.** Because v7 is not installed in production, decision cycles are not journalled there at all today. A Gemini audit trail would therefore also exist **only on temporary databases** until a production migration is separately authorised (§13).
- **(review) The full RE result is not in the cycle result.** The full result (`proposal` with `stop_loss`, `take_profit` and `valid_until_utc`; `validations` per mandatory area; `unverified` with free-text reasons) exists only in the `rows` local of `_run`, as `rows[i]["re"]` (`decision_cycle.py:432-437, 471`). The opportunity set, the API response and the v7 journal carry only the `_re_view` summary (`opportunities.py:287-309`): status, ratios, validity, reason lists and version. They hold **no** `validations`, SL, TP or proposal. The same applies to the calendar: the full `CalendarSnapshot` (with `actual`, `forecast`, `previous` and `source_event_id`) is the `snapshot` local of `_run` (`decision_cycle.py:474-476`). The calendar view and the result's `calendar.snapshot.relevant_events` carry only `event_name`, `currency`, `impact_label`, `impact` and `scheduled_at_utc` (`event_risk.py:140-149, 268-273`).

---

## 3. Architectural invariants

These hold in every mode; each is backed by tests (§15).

| # | Invariant | How it is preserved |
|---|---|---|
| I-1 | M15 is the only decision-eligible timeframe | Targets are re-derived from `timeframe == "M15"` inside the review code, never from a flag (§5) |
| I-2 | H1, H4 and D1 are research-only and never influence M15 | They are never submitted. H4 appears only as a labelled context field inside an M15 request (§6), and cannot affect eligibility or permission |
| I-3 | Only the coordinator-preferred candidate goes through the RE | Unchanged: Gemini runs after `_member`; it never calls `coordinate` or `RiskService` |
| I-4 | The RE is the final authority on risk approval | Gemini never reads or writes an RE result field; actionability stays in `classify_opportunity` |
| I-5 | Gemini cannot turn `REJECTED` or `UNVERIFIED` into approval or actionability | No mapping from Gemini output to a classification or an RE status exists; `ALLOW_REVIEW` maps to *no restriction* |
| I-6 | Gemini can only keep or lower permission (ENFORCE only) | Its output enters the existing lower-only resolver as restriction codes |
| I-7 | Shadow results never influence a decision, ranking, permission, fallback or execution | SHADOW runs after resolution, identity and journalling; its output is kept outside `opportunity_set` and `final_decision` (§4.3) |
| I-8 | No new candidate-selection or ranking mechanism | Gemini is called per opportunity after ranking; its output is never read by `coordinate` or `rank` |
| I-9 | OFF is the default; no periodic calls, no loop, no polling | Calls only inside `DecisionCycleService.run`, an explicit request (§4) |
| I-10 | Execution DISABLED; production `COST_TERMS` empty; no production migration, restart, deployment or scheduler activation | Not touched by any proposed change |

---

## 4. Proposed integration architecture [P]

### 4.1 Components

| Component | Kind | Responsibility |
|---|---|---|
| `src/johanna/context_review.py` (new) | **Pure**, no network imports | Eligibility (§5), request builder with allow-list (§6), response validator (§7), outcome-to-restriction mapping (§8), assessment key and cache key |
| `src/johanna/adapters/gemini.py` (new) | Provider adapter (stdlib `urllib`, following `adapters/twelve_data.py` and `adapters/fred.py`) | Transport, key from the environment, per-call deadline, bounded retry, usage limiter, circuit breaker, response-envelope checks; injectable transport and clock |
| `ContextReviewService` (in `context_review.py`, or a small new module) | Orchestration | Holds the mode, adapter, cache and limiter; exposes `assess_enforce(oset, calendar, calendar_snapshot, now)` and `assess_shadow(result, rows, calendar_snapshot, now)`, which return assessment records; never raises (any exception → `UNAVAILABLE`). **(review)** Both receive the full `CalendarSnapshot` (the only source of `actual`, `forecast`, `previous`; §2.4). SHADOW also receives `rows`, the only source of the full RE result (§2.4, §5.2), and reads it **without modifying it** |
| `DecisionCycleService` (existing) | One optional constructor argument `context_review=None` | Calls the service at the two points below **only** when it is not `None` and its mode is not `off` |

### 4.2 ENFORCE insertion (not authorised; specified for completeness)

Between `decision_cycle.py:485` (calendar attached) and `:486` (`resolve`):
0. **(§25 DQ-3)** Targets with any deterministic calendar restriction are **not called**; they are recorded as `not_called` (`CALENDAR_RESTRICTED`) with no Gemini restriction code added. **(§25 DQ-2)** No call starts once the per-cycle context budget is exhausted (`CONTEXT_DEADLINE` → `WAIT`).
1. `records = context.assess_enforce(oset, calendar, now=clock())`, for targets per §5.1.
2. For each target opportunity, attach `o["context_review"] = record`.
3. `decision = resolve(oset, calendar, instant=clock())`: a **fresh clock reading** replaces the pre-built `resolved_at`, so that a slow call cannot hide `PROPOSAL_EXPIRED`.
4. `final_decision.py` reads `o["context_review"]` in `_restrictions`, in the same way it reads `calendar`, and `_review_guard` requires a valid bound `ALLOW_REVIEW` (§8.3; this needs the U-12 change specification).
5. `outcome_cycle_id` already covers restriction codes, so a changed context outcome is a new cycle.

**(review) Consequences that must be stated:**
- **The call precedes the replay check.** Steps 1-3 run before `outcome_cycle_id` and the replay check (`decision_cycle.py:487-494`). A replay therefore avoids a provider call **only** if the assessment cache (§13.3) is hit first. Within one process, the cache serves an identical request. After a restart, the in-memory cache and `self._results` are both empty, so an identical cycle makes a new call. The model's output can differ (non-determinism), and so can `outcome_cycle_id`. This is consistent with the accepted H1/M1 rule (a changed outcome is a new cycle), but it means **ENFORCE replay is sound only within a process**. Durable deduplication across restarts needs the staged store (§13), which does not exist in production. **[AP]** The stage 5 specification must decide whether ENFORCE requires a durable store.
- **Is the fresh clock reading sufficient?** **Partly [V].**
  - **Proposal expiry:** covered. `_restrictions` and `_review_guard` compare `valid_until` with `instant` (`final_decision.py:127, 163`).
  - **Calendar event windows:** not affected by call delay. `assess_opportunity` tests every event against the whole interval `[instant, valid_until]` (`event_risk.py:173, 190, 227`).
  - **Calendar freshness and exposure age:** these are evaluated at the pre-call `resolved_at` (`event_risk.py:261`; `opportunities.py:531`), so they could lapse during the call by up to the overall deadline (§10).
  - **[AP]** The stage 5 specification must either re-evaluate freshness and exposure age with the post-call reading, or accept explicitly that staleness is bounded by the deadline. Both options are lower-only if they are implemented as additional restrictions.
- **The RE cannot be bypassed.** Gemini output enters only as restriction codes in `_restrictions` and as an extra condition in `_review_guard`. No mapping exists to `classification`, `actionable` or `re` (I-4, I-5). Every existing condition is still evaluated (§8.3).

### 4.3 SHADOW insertion

**(review) Corrected placement:** after `decision_cycle.py:524` (journal record written **and** the result deep-copied into `self._results`), and before `self.last` is set (`:527`) and the result is returned. On the replay path (`:489-494`), after `stored["journal"]` is set. *(Timing still applies: SHADOW runs after the authoritative result is stored. Since §25 DQ-4, its output goes only to the research store, never to the response.)*
1. `shadow = context.assess_shadow(result, rows, snapshot, now=clock())`, for targets per §5.2.
2. ~~The response is `{**result, "context_shadow": shadow}`: a **separate top-level key**, labelled `research_only: true`. `opportunity_set`, `final_decision`, `calendar`, `transition`, `cycle_id` and the v7 journal content are untouched. **`context_shadow` is never written into `self._results`**, so a later replay cannot return a stale shadow record as though it were the stored outcome. Whether `self.last` (exposed by `GET`) carries the shadow key is part of DQ-4 **[AP]**.~~ **Superseded by §25 DQ-4:** there is **no `context_shadow`** in `POST` or `GET` responses, and no individual shadow assessment in `self._results` or `self.last`. The response is the unchanged authoritative result.
3. Shadow records go to the separate staged store (§13). **(review)** Where no staged store is installed (always the case in production today), shadow records exist **only** in the response and in process memory. **No durable shadow trail exists**, and the design must not imply one (§13.0). **Current design (§24 item 1, §25 DQ-4):** individual shadow assessments exist **only** in the Design C research store, and no provider call is made without it (`CONTEXT_STORE_UNAVAILABLE`).
4. **Replay:** a cache keyed by the assessment key (§13.3) means a repeated identical cycle makes no new provider call **within the same process**. **(review)** The cache is process-local. Across restarts, a repeat call is prevented only by a lookup in an installed staged store. Without one, a restart followed by an identical cycle makes a new call, so the usage caps (§10) remain the binding control.
5. **(review) API surface:** the frontend renders only named keys (`web/modules/decision_cycle.js:116-166`; the result's top-level keys are never iterated), so an unknown key is not rendered [V]. Other API consumers would see an additional key. Exposure in the payload is DQ-4 **[AP]**. **Superseded by §25 DQ-4:** no per-assessment exposure; aggregate status only through an internal read-only interface, subject to verified access controls.

**Why after the journal write:** the authoritative decision is complete and persisted before any provider interaction. A provider failure, a timeout or a malformed response cannot affect it.

### 4.4 OFF

`context_review is None`, or mode `off`: neither block runs. There are no imports of the adapter on the path, no `context_shadow` key, no network dependency, and no behaviour change. This is the **default**.

---

## 5. Candidate eligibility

### 5.1 ENFORCE targets [P]

An opportunity is assessed only when **all** of the following hold. They are re-derived inside `context_review`:
1. `timeframe == "M15"`;
2. `classification == "ACTIONABLE"` and `actionable is True` (this already implies the coordinator-preferred candidate with a consistent, bound `APPROVED_FOR_MANUAL_REVIEW`; `opportunities.py:322, 379-417`);
3. `re.valid_until_utc` parses and is later than now plus the safety margin (§10);
4. its member row has `status == "complete"`;
5. **(§25 DQ-3)** its calendar assessment has **no** restriction (otherwise `not_called`, `CALENDAR_RESTRICTED`).

### 5.2 SHADOW targets [P]: U-3 RESOLVED, Option (a) (§22)

An opportunity is assessed only when **all** of the following hold:
1. `timeframe == "M15"`;
2. it is the member's coordinator-preferred candidate **and** carries an RE view (`o["re"]` not null), so the RE result already exists;
3. the RE status is **`APPROVED_FOR_MANUAL_REVIEW`**. This is the **only** eligible status (U-3 decision, §22);
4. `re.valid_until_utc` parses and is in the future (beyond the margin).

**Calendar-restricted targets (§25 DQ-3):** SHADOW may assess U-3-eligible calendar-restricted candidates when a calendar snapshot exists and parses (including labelled `stale` or `coverage_incomplete` snapshots). It skips unavailable or malformed snapshots and records the reason. The calendar-restricted status is recorded in the research assessment. This never affects the decision.

**Consistency requirement [P] (fail closed):** an `APPROVED_FOR_MANUAL_REVIEW` result that fails binding or self-consistency is classified `UNVERIFIED_RESEARCH`, not `ACTIONABLE` (`opportunities.py:386-417`). It is therefore **not** eligible. In effect, SHADOW targets are the M15 opportunities classified `ACTIONABLE`, the same population as the §5.1 ENFORCE targets. SHADOW differs from ENFORCE only in when it runs and in having no effect (§4.3).

**Background to the decision (review and §21):** the paragraphs below are kept as the rationale.

**(review) The originally proposed rule never matches.** The original text proposed "`UNVERIFIED` where every unverified item is in area `costs`". The review ran this on a synthetic in-memory fixture (`tests/r45_fixtures.py`, one M15 buy, `cost_terms=CostTerms()`; no network, no journal, no files written).
- The RE returns `UNVERIFIED` with **four** unverified items: `costs/net_reward_risk`, `per_trade_risk/limit`, `daily_risk/limit` and `margin/margin_volume`.
- Validations: `data`, `construction` and `broker` passed; `per_trade_risk`, `daily_risk`, `margin` and `costs` unverified.
- No rejections.
- With the fixture's complete cost terms, the same candidate is `APPROVED_FOR_MANUAL_REVIEW` with no unverified items.

The three non-cost items are a **consequence** of the missing cost terms (risk limits, sizing and margin need established transaction costs), but that causal link exists only in **free-text** reasons ("transaction costs not established"). No structured field records it. Also, `_Result.status()` returns `UNVERIFIED` whenever any mandatory area is not `passed`, even with an empty unverified list (`risk_engine.py:408-415`).

So, from the data the RE exposes today:
- the rule as written selects **nothing** in production;
- "unverified only because of costs" **cannot be proven** structurally.

**With production `COST_TERMS` empty, no candidate is `APPROVED_FOR_MANUAL_REVIEW`. Every §5.1 and §5.2 target set is therefore empty. This is an accepted limitation (§22), not a reason to weaken eligibility.**

Parsing free text is rejected because it is fragile and not authoritative. **U-3 decision (§22):**
- **(a) ADOPTED:** SHADOW assesses `APPROVED_FOR_MANUAL_REVIEW` only. It has no production targets while `COST_TERMS` stay empty (accepted).
- **(b) DEFERRED:** structured RE evidence, including accounting for skipped checks, goes to a separately scoped Risk Engine improvement. No RE change is authorised.
- **(c) REJECTED, including its strict reading ("costs not established", §21.5):** missing cost information can conceal independent risk failures (§21.3, S11 vs S12). As originally worded, it was a rule on the full RE result: `validations` for `data`, `construction` and `broker` are `passed`; no rejections; every non-passed area is in {`costs`, `per_trade_risk`, `daily_risk`, `margin`}. Its weakness is that it **assumes** that unverified risk, sizing or margin can only result from costs. That is not proven, because those areas could be unverified for other reasons (for example, missing contract data).

**Investigated in §21 (5 Dec 2026):** missing costs also suppress seven independent downstream checks without recording them, so "cost-only" is not observable from the current RE result (§21.3, S11 vs S12). Option (c) as written also admits independent `daily_risk` gaps (S3). The recommended disposition (§21.10) was adopted as Option (a) (§22).

**Excluded from SHADOW (U-3 decision, §22):**
- **every `UNVERIFIED` result**, including candidates that appear to be unverified only because cost information is missing. Neither free-text reasons nor the current full internal RE result may be used to classify a candidate as "cost-only";
- `REJECTED`: an RE rejection is final, and assessing it would invite treating it as a candidate;
- an `APPROVED_FOR_MANUAL_REVIEW` result that is unbound or inconsistent (classified `UNVERIFIED_RESEARCH`);
- candidates whose RE assessment raised an exception (`re: None`).

**Validity window and SL/TP for eligible (approved) candidates [V: §21.4 S1]:**
- An approved result always has a constructed proposal, because the proposal is built before any later check (`risk_engine.py:1334`). It carries `entry_price`, `stop_loss`, `take_profit` and `valid_until_utc`.
- The `_re_view` does **not** carry SL or TP, so evaluation labelling (§14) must read them from `rows` and store them in the staged store; they are never sent to Gemini.
- Proposal completeness on `UNVERIFIED` paths is no longer an eligibility question, because those candidates are excluded. §21.3 keeps the findings.

**(review) Identifiers:** `opportunity_id` equals `candidate_id` when the strategy supplies one. Otherwise it is a fallback `"opp-" + fingerprint([strategy_id, duplicate_key])` (`opportunities.py:341-342, 364`; the fixture confirmed equality). The request's `candidate_ref` and the assessment key use `opportunity_id`. `candidate_id` is recorded separately, and may be null.

### 5.3 Never assessed [P]

- H1, H4 and D1 members (I-2);
- non-preferred, deferred, tied or candidate-only opportunities;
- any opportunity in a member that is `incomplete`;
- any opportunity selected *because another was vetoed* (§9).

### 5.4 Edge cases [P]

| Situation | Behaviour |
|---|---|
| No eligible target | No call; no shadow record (ENFORCE: nothing to restrict) |
| Candidate missing or malformed (no `opportunity_id`, unparsable `valid_until_utc`, missing direction) | Not eligible. ENFORCE: if it is ACTIONABLE but malformed → `UNAVAILABLE` (`CONTEXT_INPUT_INVALID`) → `WAIT` |
| Stale (the analysis `as_of_utc` is older than the RE's analysis-age policy) | The RE already handles staleness. No further rule is invented; the candidate's `valid_until_utc` governs |
| Expired, or the deadline is ≤ 0 | No call; `UNAVAILABLE` (`CONTEXT_DEADLINE`) |
| Duplicated (same `candidate_id` in a replayed or repeated cycle) | Served from the cache by assessment key; no new call |
| No longer valid when the response arrives | Discarded as late; `UNAVAILABLE` (`CONTEXT_LATE`) |

---

## 6. Gemini request contract [P]

### 6.1 Principles

- **Strict allow-list.** The request is built field by field from named sources; no mapping is forwarded wholesale, and unknown fields are dropped and counted.
- **Never sent:**
  - API keys and credentials;
  - account login, server, balance, equity, margin, positions or exposure;
  - position size, monetary risk, entry, stop-loss and take-profit (excluded until a documented requirement is separately approved);
  - personal information;
  - raw bars.

### 6.2 Fields

All fields are permitted in both SHADOW and ENFORCE unless stated otherwise.

| Field | Type | Req. | Source in Johanna [V] | Validation | Why Gemini needs it |
|---|---|---|---|---|---|
| `schema_version` | string | yes | constant | `"context-request/1"` | Versioning |
| `prompt_version` | string | yes | constant in `context_review` | non-empty | Audit; cache key |
| `candidate_ref` | string | yes | `opportunity_id` (= strategy `candidate_id` when present, else the `"opp-"` fallback; `opportunities.py:341-342, 364`) | non-empty, ≤ 128 chars | Correlation; must be echoed |
| `symbol` | string | yes | member `symbol` (canonical pair) | `pair_legs(symbol)` resolves (`opportunities.py:120`) | Currency relevance |
| `timeframe` | string | yes | opportunity `timeframe` | must equal `"M15"` | States the horizon |
| `strategy_id` | string | yes | opportunity `strategy_id` | in `STRATEGY_IDS` (`risk_engine.py:123-128`) | Thesis type |
| `direction` | string | yes | opportunity `direction` | `bullish` or `bearish` | Direction-specific risk |
| `candle_as_of_utc` | ISO UTC | yes | opportunity `as_of_utc` | parses; aware | Point in time |
| `valid_until_utc` | ISO UTC | yes | `re.valid_until_utc` (`risk_engine.py:1398-1409`) | parses; later than now | Validity window |
| `re_status` | enum | yes | `re.status` | `APPROVED_FOR_MANUAL_REVIEW` only, in both modes (U-3 decision, §22) | Context only |
| `strategy_reason_codes` | string[] | yes | opportunity `reason_codes` | ≤ 20 items, each ≤ 64 chars, `[A-Za-z0-9_.:-]` | Why the candidate exists |
| `strategy_cautions` | string[] | no | opportunity `cautions` | ≤ 10 items, each ≤ 200 chars | Known weaknesses |
| `market_state` | object | no | analysis envelope result labels (bias, volatility regime, session) [A: exact field paths to be fixed in stage 5] | closed label sets only | Minimal technical context |
| `h4_context` | object | no | M15 envelope H4 context (`market_analysis.py:61-69, 402-410`) | labels only, plus `availability`; carries `"role": "context_only_not_decision_input"` | Labelled context (I-2) |
| `calendar.snapshot` | object | yes | calendar view: `retrieved_at_utc`, `status`, `code` (`event_risk.py:91-163`) | ENFORCE: status must be `usable`; SHADOW: any status (recorded) | Freshness |
| `calendar.events[]` | object[] | yes (may be empty) | **(review)** the full `CalendarSnapshot.events` (`CalendarEvent`, `adapters/economic_calendar.py:36-50`; the `snapshot` local of `_run`), **not** the calendar view, which lacks `actual`/`forecast`/`previous` (§2.4). Events for either leg, impact ≠ low (classified with the existing `map_impact` and `relevance`), within ±12 h of the candle [P] | ≤ 20; each has `event_ref`, `name`, `currency`, `impact_label`, `scheduled_at_utc`, `actual`, `forecast`, `previous` (each may be null; never inferred). **`event_ref`** is a Johanna-derived deterministic id (for example, a hash of source, currency, name and scheduled time), because `source_event_id` is optional and may be `None` | Core context |
| `calendar.deterministic_result` | object | yes | the opportunity's calendar restrictions (`o["calendar"]`), in both modes. Under the U-3 decision, every target is `ACTIONABLE`, so the deterministic filter has always run (`event_risk.py:263-267`). The former SHADOW value `"not_assessed_for_unverified"` (Addendum A §22.2 item 5) is no longer needed; if `o["calendar"]` is ever absent, the input is invalid (`CONTEXT_INPUT_INVALID`) | codes only | Prevents duplicating and contradicting the deterministic filter |
| `headlines[]` | object[] | **no** (U-5 deferred) | none | must be absent until U-5 is approved | — |
| `ml_output` | — | **forbidden** | does not exist | must be absent | — |

**Size budget [P] (review: corrected):** the serialised request is at most 12 KB.
- The original rule ("drop the oldest events") was unsafe. The oldest events in a ±12 h window can be the most decision-relevant (a release that has just happened, with its `actual`), and a silent cut makes `ALLOW_REVIEW` rest on incomplete context.
- Corrected rule: event selection is deterministic and documented (the ≤ 20 cap is applied by proximity to the candle, and every relevant event inside the deterministic filter's windows is always kept). If the request still exceeds the budget, **no call is made**; the result is `UNAVAILABLE` (`CONTEXT_INPUT_TOO_LARGE`), so ENFORCE gives `WAIT`, and SHADOW records it.
- The number of events omitted by the cap is sent as `calendar.events_omitted` and recorded. **[AP]** Approve the selection rule and the 12 KB value (DQ-2). *Superseded: §23.3.2 recommends instead **no truncation** (more than 20 qualifying events → `CONTEXT_INPUT_TOO_LARGE`) and defines the size measures (§23.3.3). **Approved as design (§24 items 4 and 5)**; 20 events and 12 KB are provisional.*

Text values are stripped of control characters, and untrusted strings (event names) are length-capped.

**Request fingerprint (review):** `request_fingerprint` is computed over the canonical request **excluding** volatile values that do not change the context (request time, ages, attempt counters). Calendar `retrieved_at_utc` is included, because a refresh is a new context; the cost is a new call per calendar refresh, bounded by the caps **[AP]**. *Superseded: §23.2-§23.3 recommend instead excluding `retrieved_at_utc` (a not-modified refresh re-stamps it without any content change) and hashing the selected-event content. **Approved as design (§24 item 2)**: `retrieved_at_utc` is recorded for provenance, not hashed.*

---

## 7. Gemini response contract [P]

### 7.1 Model-produced fields

The model returns only these fields.
- **(review) Label corrected [PV] → [UPV]:** the JSON Schema keywords the provider supports are **not verified**. The list `type`, `properties`, `required`, `enum`, `items`, `maxItems`, `additionalProperties` came from a summary, not a verified reading of the official reference. Its verification belongs to U-9 (stage 2).
- **Johanna's local validation (§7.3) is authoritative whatever the provider enforces.** No reliance is placed on provider-side schema enforcement, strict mode or keyword support. Every response is validated in full, and any deviation gives `UNAVAILABLE`.
- The invalid-response rate is a measured quantity (§14 availability), not an assumption.

| Field | Type | Required | Rule |
|---|---|---|---|
| `schema_version` | string | yes | `"context-response/1"` |
| `candidate_ref` | string | yes | must equal the request's `candidate_ref` |
| `outcome` | enum | yes | `ALLOW_REVIEW`, `DELAY`, `VETO`, `INSUFFICIENT_DATA` |
| `reason_codes` | enum[] | yes | ≤ 5, from: `NO_CONTEXTUAL_CONCERN`, `SCHEDULED_EVENT_RISK`, `RECENT_DATA_SURPRISE`, `CENTRAL_BANK_COMMUNICATION`, `HOLIDAY_OR_THIN_LIQUIDITY`, `CONFLICTING_CONTEXT`, `DIRECTION_CONTRADICTED_BY_CONTEXT`, `CONTEXT_STALE`, `CONTEXT_MISSING` |
| `cited_event_refs` | string[] | yes | ≤ 10; each must be an `event_ref` that was supplied |
| `cited_headline_refs` | string[] | yes | must be empty while there are no headlines |
| `context_freshness` | enum | yes | `fresh`, `partly_stale`, `stale`, `none` |
| `uncertainty` | enum | yes | `low`, `medium`, `high`; **recorded only, never used in logic** (not calibrated) |
| `explanation` | string | yes | display only; never parsed; truncated at 600 chars for display |

`UNAVAILABLE` is **never** model-produced; Johanna assigns it when no valid assessment exists. Approval states (`APPROVED_FOR_MANUAL_REVIEW`, `REVIEW_MANUAL`) are not in any enum.

### 7.2 System-added fields

- `assessment_id` (ULID), `assessment_key` (§13.3), `mode`;
- `cycle_input_id`, `cycle_id` (ENFORCE: after resolution; SHADOW: the resolved `cycle_id`), `opportunity_id`, `candidate_id`;
- `request_fingerprint` (SHA-256 of the canonical request), `prompt_version`, `provider`, `model_id` and the model version, if returned;
- `requested_at_utc`, `received_at_utc`, `valid_until_utc`, `latency_ms`, `attempts`;
- `validation_status` (`valid` or `invalid`), `failure_code`;
- `used_by_resolver` (ENFORCE only; always `false` in SHADOW), `mapped_restriction`.

### 7.3 Validation (in order; the first failure gives `UNAVAILABLE` with its code)

1. **Transport:** HTTP 200, a normal finish reason, no tool call, no grounding metadata [UPV: exact fields, U-9] → else `CONTEXT_PROVIDER_ERROR` or `CONTEXT_INVALID_RESPONSE`.
2. **Parse:** strict JSON (`allow_nan=False`) → `CONTEXT_INVALID_RESPONSE`.
3. **Schema:** exact key set; enums; types; list lengths → `CONTEXT_INVALID_RESPONSE`.
4. **Identity:** `candidate_ref` equals the request's, and the response is matched to the in-flight `assessment_key` → `CONTEXT_IDENTITY_MISMATCH`.
5. **References:** every cited ref was supplied → `CONTEXT_UNSUPPORTED_CLAIM`.
6. **Consistency:**
   - `DELAY`/`VETO` must cite ≥ 1 supplied ref, or carry `CONTEXT_STALE`/`CONTEXT_MISSING`, in which case the outcome is re-labelled `INSUFFICIENT_DATA`;
   - `ALLOW_REVIEW` with any concern code, or with `CONFLICTING_CONTEXT`, is invalid;
   - `NO_CONTEXTUAL_CONCERN` is allowed only with `ALLOW_REVIEW`;
   - failure code: `CONTEXT_INCONSISTENT`.
7. **Staleness:** if the request's calendar snapshot was not `usable` and the outcome is `ALLOW_REVIEW` → invalid (`CONTEXT_STALE_INPUT`).
8. **Timeliness:** `received_at_utc < valid_until_utc − margin` → else `CONTEXT_LATE`.

---

## 8. OFF / SHADOW / ENFORCE modes

### 8.1 Comparison

| Aspect | OFF (default) | SHADOW (not yet authorised; needs a change proposal) | ENFORCE (**not authorised**; needs separate approval after the shadow evaluation) |
|---|---|---|---|
| Provider calls | None | Only inside an explicit cycle, for §5.2 targets | Only inside an explicit cycle, for §5.1 targets |
| Position in the verified order (§2) | — | After resolution, identity and journal write (§4.3) | Between calendar and resolution (§4.2) |
| Effect on `final_decision`, ranking, `cycle_id`, v7 content | None | **None** | Lower-only restriction codes |
| `UNVERIFIED` candidates | Existing handling | **Never assessed** (U-3 decision, §22), including apparently cost-only cases | Not assessed; never approved |
| `ALLOW_REVIEW` | — | Recorded | No restriction; never an approval |
| `DELAY` | — | Recorded | `CONTEXT_DELAY` → `WAIT` |
| `VETO` | — | Recorded | `CONTEXT_VETO` → `REJECT` (that opportunity; §9) |
| `INSUFFICIENT_DATA` | — | Recorded | `CONTEXT_INSUFFICIENT_DATA` → `WAIT` |
| `UNAVAILABLE` (any failure) | — | Recorded as unavailable, with its code | `CONTEXT_UNAVAILABLE` → `WAIT` |
| Assessment missing for a target (defect) | — | Recorded as a defect | `CONTEXT_NOT_ASSESSED` → `WAIT`; the review guard also withholds |
| Result exposure | — | **Research store only (§25 DQ-4).** No `context_shadow` in responses, `self._results` or `self.last`. Aggregate status through an internal read-only interface only. ~~`result["context_shadow"]`, labelled research-only~~ (superseded) | Inside the opportunity's restrictions and explanation, labelled advisory |
| Persistence | — | Staged context store (temporary or experimental databases only, §13.0). **(review)** None in production: the response and process memory only | Restriction codes in v7 `final_decision.content` (where v7 is installed), plus the staged context store |
| Execution | Disabled | Disabled | Disabled unless separately authorised |

### 8.2 Mode transitions [P]

- Configuration only: `[context_review] mode`, combined with the existing `gemini_enabled` (`config.py:35`).
- Startup check: if the mode is not `off`, then `gemini_enabled` must be `true`, and `mode = "enforce"` additionally requires an explicit `enforce_authorised = true` key. Otherwise startup fails with a configuration error, following the existing pattern for `execution_enabled` (`config.py:167-174`).
- Mode is never changed at runtime through the API.

### 8.3 ENFORCE `REVIEW_MANUAL` conditions

`REVIEW_MANUAL` still requires every existing condition:
- ACTIONABLE, RE-approved, on M15;
- M15 members complete;
- exposure trusted;
- no conflict;
- proposal not expired;
- calendar clear;
- the review guard passes.

On top of those, it requires **a valid, bound `ALLOW_REVIEW`**. `ALLOW_REVIEW` alone adds nothing.

**(review) Monotonicity check [V for the resolver as it stands]:** every Gemini outcome maps either to *no restriction* (`ALLOW_REVIEW`) or to a restriction code. Restrictions can only move a row from `REVIEW_MANUAL` to `WAIT` or `REJECT`. `_restrictions` gives `REJECT` for non-temporary codes and `WAIT` for temporary or unrecognised ones (`final_decision.py:45-59, 249-261`). An unrecognised code fails closed to `WAIT` with `UNRECOGNISED_RESTRICTION`. The new codes must be added to the temporary set (`CONTEXT_DELAY`, `CONTEXT_INSUFFICIENT_DATA`, `CONTEXT_UNAVAILABLE`, `CONTEXT_NOT_ASSESSED`) and to the non-temporary set (`CONTEXT_VETO`). Until they are, they still fail closed to `WAIT`. On a row that is already `WAIT` (calendar), a `VETO` makes it `REJECT`. That is still a reduction in permission (DQ-3).

---

## 9. Veto and fallback policy

### 9.1 What the code does today [V]

- **Within a member:** there is no fallback. One preferred candidate at most; if the RE rejects it, or it is restricted, no deferred strategy is re-coordinated or RE-assessed in that cycle (`decision_cycle.py:430-442`; `strategy_coordination.py:570-588`).
- **Across members:** `resolve` presents the best rank group still `REVIEW_MANUAL` (`final_decision.py:277-298`). If the top-ranked opportunity is restricted (calendar today), another member's opportunity can be presented. That opportunity has its own complete RE assessment and calendar assessment.

### 9.2 Options

| Question | **Option A: cycle-level fallback** (a lower-ranked candidate may be considered after a veto) | **Option B: no fallback after a veto** |
|---|---|---|
| Supported today? | **Across members:** yes, it is the existing resolver behaviour. **Within a member:** no; it would need re-coordination that excludes the vetoed strategy, plus a second RE call | **Within a member:** yes, structurally (there is no re-selection). **Across members:** no; it would need a new resolver rule that blocks presentation of other members' opportunities after a veto |
| Code changes | Within a member: substantial (`_member`, coordinator inputs, a second RE path) | Across members: a new resolver rule and code |
| Changes the meaning of coordinator ranking? | Within a member: **yes**. A deferred strategy ("competing for the same risk budget") would become a backup chosen *because of Gemini*. Across members: no; `rank` is unchanged | Within a member: no. Across members: no change to ranking, but a veto would suppress an unrelated pair |
| Gemini indirectly influencing selection? | Within a member: **yes**, it would decide which strategy the RE assesses (forbidden by I-3, I-8). Across members: no new influence beyond what restrictions already do; every presented opportunity independently earned its standing | Across members: a veto on one pair would block an independently approved, independently assessed pair, contrary to U-6 ("must not affect unrelated candidates") |
| Journalling | Original, veto and fallback rows all in the v7 content and the context table | Vetoed row plus the blocked others (new code) |
| Inheriting the vetoed candidate's approval | Across members: impossible, since each opportunity carries its own RE view, calendar result and (ENFORCE) its **own** context assessment bound by `opportunity_id` and request fingerprint | n/a |
| Duplicates and repeats | Replay by `outcome_cycle_id`; the cache prevents new calls | Same |

### 9.3 Decision: APPROVED as design (§25 DQ-1; ENFORCE unauthorised)

**Option B within a member, and the existing resolver semantics across members.**

1. **Within a member:** a `VETO` rejects that candidate (`CONTEXT_VETO` → row `REJECT`). **No other strategy of that member is selected, coordinated or RE-assessed in the cycle.** This needs no code change: it is the current structure, and the design must not add re-selection.
2. **Across members:** keep the resolver unchanged. Another member's opportunity can be presented only if it has, independently:
   - its own coordinator preference;
   - its own complete RE approval;
   - its own calendar assessment;
   - in ENFORCE, its own valid `ALLOW_REVIEW`, bound to its own `opportunity_id` and request fingerprint;
   - and it passes the review guard.

   Nothing is inherited from the vetoed candidate.
3. **Reasoning:**
   - Option A within a member would make Gemini a selector of strategies, violating I-3 and I-8, and would need a second RE path.
   - Option B across members would let one pair's context veto suppress a different, independently approved pair, violating U-6, and would add new resolver logic.
   - The recommendation needs **no change** to ranking or selection, and exactly mirrors how calendar restrictions already behave.
4. **Correlated pairs** (for example EURUSD and GBPUSD sharing USD) are handled by each pair's own assessment, not by propagation. If USD news is relevant, both requests carry the same events, and each assessment can veto its own candidate.
5. **Journalling (ENFORCE):**
   - the vetoed opportunity's row state `REJECT` and `CONTEXT_VETO` are in v7 `final_decision.content`;
   - the presented list shows any other opportunity;
   - each context row records `used_by_resolver`, its opportunity's row state and the cycle's `presented` list (§13).
6. **Duplicates:** a repeated identical cycle is a replay, with no new call (cache). A changed Gemini outcome changes `outcome_cycle_id`, so it is recorded as a new cycle, as today.

**Remaining evidence gap:** none for the safety decision. The behavioural question of whether presenting another pair after a veto is *desirable* for a user (rather than safe) is a product preference. The recommended default is the safer, unchanged resolver semantics, and the shadow evaluation can measure how often it arises.

---

## 10. Failure handling [P]

**Status (§25 DQ-2):** the values below are **provisional** design values where marked; the circuit breaker, usage-cap values and per-cycle budget value are **deferred**. Where an existing value is reused, it is cited.

| Parameter | Proposed value | Basis |
|---|---|---|
| Per-attempt timeout | 10 s (**provisional**) | Matches `CachedEconomicCalendar(timeout=10.0)` (`adapters/economic_calendar.py:392`) |
| Retries | at most 1 (transient errors only) (**provisional**) | Bounded; the cycle runs inside a lock |
| Backoff | 0.5 s before the single retry (**provisional**; 0.5 s × 2^attempt pattern) | Matches the Twelve Data pattern (`adapters/twelve_data.py:202, 260`) |
| Safety margin before `valid_until_utc` | 60 s (**provisional**) | Proposed |
| Overall deadline per target | min(timeout × (retries + 1) + backoff, `valid_until` − now − margin) (**provisional**; at most about 20.5 s) | §25 DQ-2 (backoff added) |
| Per-cycle context budget | **Required (approved rule)**; numeric value **deferred** to stage 2 | §25 DQ-2: no call starts after it is exhausted |
| Attempts per key per mode; targets and calls per cycle | ≤ 2; ≤ 4 targets; ≤ 8 calls (**provisional**) | §25 DQ-2 |
| In-memory cache | 64 entries (**provisional**); no cross-restart idempotency, does not replace Design C | §25 DQ-2 |
| Circuit breaker | opens after 3 consecutive failures; stays open for 15 min; then one trial call | Proposed; **values deferred** (§25 DQ-2) |
| Usage limits | daily and per-minute caps **strictly below** verified quotas with a headroom fraction (approved rule, §25 DQ-2) | **Values and headroom deferred** to stage 2 (U-8) |

| Failure | Retry? | Code | SHADOW | ENFORCE |
|---|---|---|---|---|
| Network timeout | once, if the deadline allows | `CONTEXT_TIMEOUT` | record unavailable | `WAIT` |
| HTTP 429 rate limit | only if `Retry-After` fits the deadline | `CONTEXT_RATE_LIMITED` | record | `WAIT` |
| HTTP 401/403 authentication | no; circuit opens until restart or configuration change | `CONTEXT_AUTH_FAILED` | record | `WAIT` |
| 5xx, outage, network interruption | once | `CONTEXT_PROVIDER_ERROR` | record | `WAIT` |
| Invalid JSON, schema failure | no | `CONTEXT_INVALID_RESPONSE` | record | `WAIT` |
| Fabricated reference | no | `CONTEXT_UNSUPPORTED_CLAIM` | record | `WAIT` |
| Stale input | no call when the calendar is unusable in ENFORCE | `CONTEXT_STALE_INPUT` | record (SHADOW may call only if the snapshot exists and parses, per §25 DQ-3; the outcome must not be `ALLOW_REVIEW`) | `WAIT` (the calendar restriction already gives `WAIT`) |
| Candidate expired before the call | no call | `CONTEXT_DEADLINE` | record | `WAIT` |
| Late response | discard | `CONTEXT_LATE` | record | `WAIT` |
| Per-cycle context budget exhausted before a target can start (§25 DQ-2) | no call | `CONTEXT_DEADLINE` | recorded as not-called or unsuccessful; no effect | `UNAVAILABLE` → `WAIT` |
| Target already restricted by the deterministic calendar (§25 DQ-3) | — | `not_called` (`CALENDAR_RESTRICTED`) | **called** if the snapshot exists and parses (restricted status recorded); skipped if unavailable or malformed | **no call**; no Gemini code added (the row is already `WAIT`) |
| Provider succeeded but the assessment could not be durably stored (§24 item 3) | no | `CONTEXT_PERSISTENCE_FAILED` | not in any response (§25 DQ-4); safe diagnostic only; excluded from evaluation (not durable) | **not used**: `UNAVAILABLE` → `WAIT` (persistence-before-use) |
| Research store cannot be confirmed available and writable before the call (§24 item 1; see the note below the table) | **no call** | `CONTEXT_STORE_UNAVAILABLE` (design vocabulary; not implemented) | no call; no assessment record; safe diagnostic only | no call; `UNAVAILABLE` → `WAIT` |
| `INCOMPLETE` attempt: an attempt row with no outcome row (crash or persistence failure after the call) | a later attempt is a **new, counted** call (no exactly-once claim) | — (state, not a code) | kept, never deleted; reported separately in availability | never used; the next request re-evaluates |
| Request exceeds the size budget (review) | no call | `CONTEXT_INPUT_TOO_LARGE` | record | `WAIT` |
| Usage limit exhausted | no call | `CONTEXT_BUDGET_EXHAUSTED` | record | `WAIT` |
| Circuit open | no call | `CONTEXT_CIRCUIT_OPEN` | record | `WAIT` |
| Duplicate request | served from the cache | — | reuse the record (observation count +1) | reuse |
| Partial cycle failure (a member incomplete) | — | — | the other members' eligible targets are still assessed | existing `CYCLE_INCOMPLETE` → `WAIT` is unchanged |
| Unexpected exception in review code | — | `CONTEXT_EVALUATION_FAILED` | record; the cycle result is unaffected | `WAIT` for every target |

**`CONTEXT_STORE_UNAVAILABLE` (approved design vocabulary, §24 item 1; proposed reason code, not implemented functionality):** the condition where the dedicated Design C research store **cannot be confirmed available and writable before a provider call**. Required behaviour:
- the provider call is **not** made;
- there is **no** fallback to an in-memory-only audit record;
- the absence of a stored attempt is **never** treated as permission to proceed;
- the failure is recorded through an available safe diagnostic mechanism (for example, the structured log line of §11.2 and the internal aggregate status of §25 DQ-4; not in API responses), **without** credentials, request or response bodies, or sensitive account data;
- it is **distinct from `CONTEXT_PERSISTENCE_FAILED`**, which applies when an assessment **cannot be durably recorded after** the call.

**Never** a silent fallback to `ALLOW_REVIEW`. There are **no background retries, retry queues or polling**: every attempt completes within the request, inside the existing cycle lock.

---

## 11. Privacy, security and cost controls

### 11.1 Outstanding provider decisions

| Item | Position | Blocks |
|---|---|---|
| U-7 | Free tier only; no billing account; strict caps. The absence of billing is **not** a complete guarantee | Stage 7 onwards |
| U-8 | Verify free-tier quotas and limits in AI Studio; record each value, date, model and uncertainty | Stage 2 |
| U-9 | Verify the request and response format, authentication, model id, token limits, error model and tool defaults from official documentation | Stage 2 |
| U-10 | Google's data-use terms are **not accepted**. Free tier [PV, terms effective 23 Mar 2026]: content used to improve Google products; human reviewers may read input and output; do not submit sensitive information. Paid tier differs [PV] | Any real data submission |
| U-14 | API key deferred to an authorised live trial | Stage 8 |

**Model** [PV, time-sensitive]: `gemini-3.5-flash-lite` (stable, free tier, standard paid pricing $0.30 in / $2.50 out per million tokens, no shutdown date announced on 5 Dec 2026). Comparator: `gemini-3.8-flash`. Both must be re-verified at stage 2.

### 11.2 Controls [P]

- **Free-tier enforcement:**
  - the project must have no billing account (U-7), recorded as a precondition with evidence at stage 2;
  - Johanna's own caps sit below the verified free-tier quotas;
  - a 429 is never retried beyond the deadline.
- **(review) "No billing account" is necessary but not sufficient.** The provider-side safeguards below are **[UPV]**: none was verified, and each must be confirmed at stage 2 with evidence. **[AP]**
  - a **dedicated** project used only for this workstream, so that no billing linked to another project or service applies;
  - evidence (a screenshot or written record, with the date) that no billing account is linked, re-checked before each live session;
  - restrictions on the API key (limited to the Generative Language API, if offered);
  - provider-side quota caps set below Johanna's caps, if the console offers them;
  - the AI Studio usage view checked against Johanna's own counter after each session, with any discrepancy stopping the trial.

  Johanna's in-process counter is lost on restart (it is in memory, §11.2 usage tracking). The daily cap must therefore be **rebuilt at startup** from the staged store, where one is installed. Otherwise, a restart resets the daily count, and only the provider's quota and the free-tier limit remain. **[AP]** If no staged store is installed, stage 8 must not proceed.
- **Usage tracking:** an in-memory counter per UTC day, persisted with each context record so it can be audited; ~~reported in `GET /api/decision/cycle` status~~ **(superseded by §25 DQ-4)**: available through an internal read-only service interface only (mode, store state, calls today, cap, circuit state), not through a potentially externally accessible API until authentication and access controls are verified. *The in-memory counter is rebuilt from the Design C store (§11.2 above); it is not a durable record.*
- **Budget exhaustion:** no call; `UNAVAILABLE` (`CONTEXT_BUDGET_EXHAUSTED`); SHADOW records it, ENFORCE gives `WAIT`.
- **Model identifiers:** a configuration value `[context_review] model` must match an allow-list in code; it is recorded in every assessment. A provider rename or route triggers a review (below).
- **Provider change review:** any change of model id, endpoint, request format or terms requires:
  - re-running stage 2 verification;
  - a new `prompt_version`;
  - a note in the evaluation log;
  - results across model versions are never pooled without recording that they were.
- **Credentials:**
  - `GEMINI_API_KEY` from the environment only (the pattern in `adapters/fred.py:71-83`), sent only in the provider's authentication header;
  - never in TOML, the journal, prompts, error messages, API responses, the frontend or logs.
- **Logging:**
  - one structured line per call (mode, outcome, failure code, latency, attempts);
  - **no** request body, response body or headers in logs;
  - exceptions are reduced to type and HTTP status;
  - a test scans logs and the journal for the key and for account fields.
- **Data minimisation:** the §6 allow-list; no data is sent before U-10 is approved, not even synthetic-but-realistic data from the live account.

---

## 12. Calendar and news boundaries

- **Calendar [V]:** the existing deterministic filter (`event_risk.py`) owns event windows (High ±30 min, Medium ±15 min), freshness (6 h) and coverage. Gemini **does not replace or reproduce** these rules. In ENFORCE, a calendar restriction already gives `WAIT` whatever Gemini says.
- **News:** U-5 is **deferred**, and no provider is selected. A future source must satisfy:
  - licensing and permitted use (including storage for research);
  - timestamp quality and publication delay;
  - historical, point-in-time availability for replay;
  - cost and free-tier limits;
  - source attribution;
  - retention terms;
  - reliability and outage behaviour.
- **Limitation:** without independent news, Gemini sees essentially the same calendar data as the deterministic filter, and may add little. Possible marginal value: interpreting `actual` against `forecast` surprises after release, clusters of events, and unclassified events. **Calendar-only context is not news intelligence**, and results must not be presented as such.
- **No future information** is used in evaluation; the request is built only from data timestamped before `requested_at_utc` (§14).

---

## 13. Journal and audit design (temporary databases only) [P]

> **Superseded storage design (§24 item 1):** the staged v8 design in §13.1-§13.5 is **replaced by Design C** (§23.1.3), a dedicated research store with its own directory, file name, migration chain and purpose marker. §13 is kept for history. Its by-value linking, append-only conventions, CHECK constraints (including `re_status = 'APPROVED_FOR_MANUAL_REVIEW'`), retention and test intentions carry over to the Design C schema (U-13). Its v8 numbering and its placement in the trading journal do not.

**Production migration is not authorised.** Production `MIGRATIONS` stays at v6, and v7 is itself staged (`journal_store.py` `MIGRATIONS_V7`; tests assert `MIGRATIONS[-1][0] == 6`). The proposal is a **staged v8** (`MIGRATIONS_V8 = MIGRATIONS_V7 + [(8, ...)]`), used only by tests and temporary experiments.

### 13.0 Where shadow records can exist (review)

- **v8 depends on v7.** Migrations are sequential (`journal_store.py:847-860, 973`), so a v8 database always contains the v7 tables. A "staged v8" therefore **cannot** exist where v7 is absent. In production (v6) it cannot be installed without the unauthorised v7 migration.
- **"Separate from v7"** means separate **tables**, written in a **separate transaction after** the v7 record, in the same database. It does not mean a separate database. The v7 tables never contain shadow data (§13.2).
- **There is no durable live shadow trail today, and none is proposed for production.** Two options for stage 8, neither approved **[AP]** (blocking for stage 8):
  - **(i)** a dedicated **experimental journal file** (not the production journal path), created with `MIGRATIONS_V8` and used only by the live shadow trial. *(Refined by Design C, approved as design in §24 item 1: its own migration chain and file name, not `MIGRATIONS_V8`.)* Its relationship to the production backend's v6 journal, its location and its retention (DQ-5) need approval.
  - **(ii)** defer the live shadow evaluation until a production migration is separately authorised.
- *§23.1 compares the designs and recommends option (i) in a refined form (Design C: a dedicated store with its own file and migration chain). **Approved as design (§24 item 1)**; creating the database needs separate authorisation.*
- Without (i) or (ii), live shadow output is **ephemeral** (response and memory only). It cannot support the §14 evaluation, cross-restart deduplication (§4.3) or the daily-cap rebuild (§11.2).

### 13.1 Tables

**`context_assessment`** (one row per distinct assessment):

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | ULID |
| `assessment_key` | TEXT UNIQUE NOT NULL | §13.3 |
| `mode` | TEXT NOT NULL | CHECK `IN ('shadow','enforce')` |
| `cycle_id` | TEXT NOT NULL | resolved cycle id. **(review)** Deliberately **no** `REFERENCES` constraint. Foreign keys are enforced on journal connections (`journal_store.py:1419`), and the v7 row may be absent (a journal error is reported, never raised: `decision_cycle.py:396-405`). An FK would make the context insert fail, or would couple it to the v7 write. Joins to `opportunity_cycle` are by value |
| `cycle_input_id` | TEXT NOT NULL | |
| `opportunity_id`, `candidate_id` | TEXT NOT NULL | |
| `symbol`, `timeframe` | TEXT NOT NULL | CHECK `timeframe = 'M15'` |
| `re_status` | TEXT NOT NULL | CHECK `re_status = 'APPROVED_FOR_MANUAL_REVIEW'` in both modes (U-3 decision, §22) |
| `provider`, `model_id`, `model_version` | TEXT | |
| `request_schema_version`, `prompt_version` | TEXT NOT NULL | |
| `request_fingerprint` | TEXT NOT NULL | SHA-256 |
| `request_content` | TEXT NOT NULL | the allow-listed request JSON (public market and calendar data only) |
| `requested_utc`, `received_utc` | TEXT | |
| `valid_until_utc` | TEXT NOT NULL | |
| `outcome` | TEXT NOT NULL | CHECK `IN ('ALLOW_REVIEW','DELAY','VETO','INSUFFICIENT_DATA','UNAVAILABLE')` (no approval states) |
| `reason_codes` | TEXT NOT NULL | JSON array |
| `cited_refs` | TEXT NOT NULL | JSON array |
| `validation_status` | TEXT NOT NULL | CHECK `IN ('valid','invalid','not_called')` |
| `failure_code` | TEXT | CHECK: non-null whenever `outcome = 'UNAVAILABLE'` |
| `latency_ms`, `attempts` | INTEGER | |
| `response_content` | TEXT | the validated model fields only (bounded); null if not called |
| `evaluation_levels` | TEXT | **(review)** JSON: `entry_price`, `stop_loss`, `take_profit` and `direction` from the full RE `proposal`, for **evaluation labelling only** (§14). They are never sent to Gemini and are absent from `request_content`. They are needed because the `_re_view` and v7 hold no SL/TP (§2.4) |
| `used_by_resolver` | INTEGER NOT NULL | CHECK `IN (0,1)`; CHECK `mode = 'enforce' OR used_by_resolver = 0` |
| `opportunity_final_state` | TEXT | the row state from `final_decision` (ENFORCE: after resolution; SHADOW: the unaffected state) |
| `cycle_final_state`, `cycle_presented` | TEXT | authoritative cycle state and presented ids (JSON); records any cross-member fallback relationship (§9) |
| `usage_day`, `usage_count_after` | TEXT, INTEGER | budget audit |
| `recorded_utc` | TEXT NOT NULL | |

**`context_assessment_observation`**: `assessment_key` PK, `first_seen_utc`, `last_seen_utc`, `observations` (may only increase). This mirrors `opportunity_cycle_observation` (`decision_cycle.py:202-212, 230-234`).

- **Indexes:** `cycle_id`; `(opportunity_id, recorded_utc)`; `(mode, recorded_utc)`; `outcome`.
- **Append-only:** triggers refuse `UPDATE` and `DELETE` on `context_assessment`, and refuse any `UPDATE` on the observation table that does not increase `observations`. This is the same pattern as the v7 tables (append-only tests in `tests/test_r45_journal_v7.py:113-143`).
- **Audit:** `append_audit(action="context_review.recorded", ...)` with the outcome and mode, never the payload.

### 13.2 Shadow versus authoritative records

- SHADOW rows have `mode = 'shadow'` and `used_by_resolver = 0`, enforced by CHECK.
- They are written **after** and **separately from** the v7 decision record.
- The v7 tables never contain shadow data.
- Every frontend rendering of shadow data carries "research only: did not affect the decision".

### 13.3 Idempotency

`assessment_key = sha256(cycle_input_id | opportunity_id | request_fingerprint | model_id | prompt_version | mode)`. *Superseded (§24 item 2, approved as design): §23.2.2 proposes replacing `cycle_input_id` with candidate identity (`opportunity_id`, `proposal_ref`, `as_of_utc`) and adding the schema versions, pending approval.*
- A repeated identical cycle produces the same key: the observation count goes up and no provider call is made (cache first, then a lookup in the staged store, **where one is installed**).
- A changed request (new calendar data), model or prompt gives a new key, and therefore a new row.

**(review) Key stability, component by component [V where cited]:**
- **`cycle_input_id`** (`opportunities.py:171-186`) covers the sorted member keys, `as_of_utc`, `snapshot_id` and completeness. It is stable for the same candle and snapshot. It does **not** cover the calendar, exposure or RE outcome; those enter through `request_fingerprint` (calendar) or are deliberately excluded (exposure, account data).
- **Calendar:** included via the events and the snapshot's `retrieved_at_utc` in `request_fingerprint` (§6.2). A calendar refresh gives a new key.
- **Prompt and model versions:** explicit components, so any change gives a new key.
- **Not included:** `cycle_id` (the outcome id). In ENFORCE it is computed **after** the call and depends on the result, so it cannot be part of the key. It is recorded as a column.
- **Mode:** shadow and enforce records never share a key.
- **Restarts:** the key itself is stable across restarts. Only the cache that uses it is process-local (§4.3).

**Observation table versus append-only (review):** `context_assessment` is append-only. `context_assessment_observation` is a deliberately **mutable** counter (the same pattern as `opportunity_cycle_observation`), constrained so that `observations` can only increase. It is an auxiliary record, not part of the audit content, and it must never be used as evidence of what was decided.

### 13.4 Retention and data minimisation

- **Stored:** only the allow-listed request (public instrument, strategy labels, calendar events) and the validated model fields. Raw HTTP bodies, headers and keys are never stored.
- **Retention:** ~~temporary experiment databases are deleted at the end of each experiment. A retention period for any future persistent store is an open decision.~~ **Superseded by §25 DQ-5** (one file per segment; retain until the segment report is reviewed; whole-file deletion only, approved and dry-run first, including backups; never automatic; durations deferred).

### 13.5 Temporary testing and rollback

- Tests create journals in `tmp_path` with `MIGRATIONS_V8`, following `tests/test_r45_journal_v7.py:24-28, 104-110`:
  - fresh v8;
  - v7 → v8;
  - `not_installed` on v6 and v7;
  - append-only behaviour;
  - CHECK constraints;
  - idempotency.
- **Rollback of an experiment:** delete the temporary database. Production is never touched.

---

## 14. Prospective shadow-evaluation protocol (framework) [P] [AP]

U-11 requires a separate, pre-registered protocol before any results are collected. This section is the proposed framework; **the observation period and the minimum sample size require your approval.**

| Element | Proposal |
|---|---|
| Unit of analysis | The **candidate**: a distinct `opportunity_id` (§5.2 identifiers), the coordinator-preferred M15 candidate meeting §5.2. Repeated cycles on the same candle count once (first valid assessment); repeats feed the consistency measure only. Clustering across candles: see below |
| Strata | Symbol; strategy; session; RE status is not a stratum: only `APPROVED_FOR_MANUAL_REVIEW` is assessed (U-3 decision, §22); calendar density (relevant events within ±2 h, yes/no) |
| Observation period | **[AP]** fixed calendar dates, chosen in advance; no early stopping on favourable results |
| Minimum sample | **[AP]** justified in advance from the precision required for the primary metric. For example, choose N so that the 95 % interval half-width of the veto-group target-first rate is at most a stated value; the protocol must state the expected veto rate used. No arbitrary number |
| Pre-registered hypotheses | H1: candidates vetoed or delayed by Gemini have a lower target-before-stop rate than those allowed. H2: Gemini restrictions agree with the deterministic calendar filter when the filter restricts. H0 is retained unless the interval excludes zero |
| Outcome labelling | After the fact, from later closed M15 bars: whether the candidate's structural target or stop was reached first within the research horizon. The SL and TP are taken from the **full** RE proposal (stored as `evaluation_levels`, §13.1) for **evaluation only**; they are never sent to Gemini. Approved candidates always carry them (§5.2; §21.4 S1). **(review) Must be pre-registered [AP]:** (1) the **research horizon**: the proposal's `valid_until_utc` governs entry validity, not outcome horizon, so a fixed number of M15 bars after the candle must be stated; (2) the **entry assumption**: whether the entry condition must first be met (if never triggered, the label is `NOT_TRIGGERED`, excluded and reported); (3) the **same-bar tie rule**: when one bar's high and low both cross target and stop, the label is `AMBIGUOUS` (or conservatively stop-first), never target-first; (4) bars come from the same feed and timeframe as the analysis, with no bar later than the horizon read; (5) unresolved at the horizon → `NEITHER`, reported separately |
| Primary metric | Difference in target-first rate between allowed and vetoed-or-delayed candidates, with a 95 % interval |
| Secondary metrics | False-veto rate (vetoed, then target first); missed-risk rate (allowed, then stopped within N minutes of a cited or relevant event; N pre-registered); agreement with calendar restrictions; availability (valid / attempted); latency (median, p95); calls and tokens per day; repeat-call consistency |
| Missing data | `UNAVAILABLE` is counted and reported as its own category, and excluded from H1 with a sensitivity analysis treating it as "allowed" and as "restricted" |
| Model and version | Every row carries the model id, version and `prompt_version`; a change starts a new analysis segment |
| Repeat consistency | A pre-declared subsample is re-sent with identical requests (within the free-tier caps); agreement is reported |
| Human review | A fixed-size random sample of vetoes and delays per week, reviewed against the cited sources for traceability and plausibility. Reviewer notes are kept with the evaluation log, never in the decision journal |
| Success criteria | Proposed for approval: availability ≥ 95 %; zero non-interference violations (§15); H1 supported with an interval excluding zero; false-veto rate reported. **Profitability is not the sole criterion**; net results require verified costs, which do not exist |
| Bias controls | Prospective only; requests built from data timestamped before the call; no historical backtest (no point-in-time calendar or news; the LLM may know post-event history); shadow output never shown as guidance during the trial |
| Practical constraint | Cycles run only when you request them, so N accrues slowly; the protocol must state the expected request cadence |
| **Model-determined groups (review)** | The allowed and restricted groups are chosen **by the model**, so H1 is an observational comparison, not a controlled one. A difference may reflect what the model keys on (for example, calendar density or session), not added value. **Required controls [AP]:** (1) a **calendar-only baseline**: the same comparison with groups set by the deterministic filter's restrictions (or by "relevant event within ±2 h"); Gemini must be shown to separate outcomes **beyond** that baseline (stratified within calendar-density strata); (2) a **permutation baseline**: the observed difference compared with the distribution under random reassignment of restriction labels at the observed restriction rate; (3) results reported within strata, never only pooled |
| **Selection and survivorship (review)** | The population is preferred M15 candidates that reached the RE and met §5.2. Results do **not** generalise to all market conditions, to non-preferred strategies or to other timeframes. Cycles are requested manually, so the timing of requests is itself a selection (for example, more requests in active sessions). The protocol must record every cycle request, including those with no eligible target, so that the selection can be described |
| **Repeated and clustered candidates (review)** | Repeated cycles on the same candle count once. Consecutive candles often re-produce the **same setup** (same strategy, direction and structural levels), and their outcomes are not independent. The protocol must define a cluster (for example, same symbol, strategy, direction and SL/TP within a tolerance over consecutive candles), and use cluster-robust intervals or count one candidate per cluster **[AP]** |
| **Sample-size realism (review)** | **Unresolved:** how often a production M15 cycle yields an eligible candidate is **unknown**. It is zero today (§5.2), and even once resolved, it depends on how often the coordinator reaches `CANDIDATE_FOR_PHASE4_REVIEW` with a preference, and on request cadence. **Evidence required:** a count of eligible candidates per requested cycle from a no-call pilot (eligibility computed, no provider call), or from historical cycle data if any exists. If the achievable N cannot reach the pre-registered precision within the period, the protocol must say so in advance, and the evaluation can then only be **descriptive** (availability, consistency, agreement), not a test of H1 |
| **Look-ahead (review)** | Request inputs are timestamped before the call. The calendar `actual` values are those in the snapshot at request time; a later revision is never used. Outcome bars are read only after the horizon has closed. The model's own training knowledge cannot be controlled, which is why there is no historical replay |
| **What a result can show (review)** | A supported H1 is a **research signal**: within the observed sample, restricted candidates had a lower target-first rate. It is **not** evidence of predictive value out of sample, of profitability, or that ENFORCE would improve results. Costs are unverified and execution is disabled, and the stage 9 decision must weigh it as such |

---

## 15. Testing strategy (to be written at implementation; none created now)

| Area | What the tests prove | Needs a mocked provider? |
|---|---|---|
| OFF equivalence | With `context_review=None` and with mode `off`, the cycle results are byte-identical to the current output for the existing R4/R5 fixtures (`tests/r45_fixtures.py`; the scenarios of `tests/test_r45_pipeline.py`, `test_r45_final_decision.py`, `test_r45_review_corrections.py`); no adapter import occurs | No |
| SHADOW non-interference | `final_decision`, `opportunity_set`, `cycle_id`, `transition` and the v7 rows are identical with shadow on or off, for every Gemini outcome including failures | Yes (fake transport) |
| ENFORCE restrictions | `DELAY` → `WAIT`; `VETO` → `REJECT`; `INSUFFICIENT_DATA`/`UNAVAILABLE`/not assessed → `WAIT`; `ALLOW_REVIEW` alone never yields `REVIEW_MANUAL`; the review guard withholds without a bound `ALLOW_REVIEW` | Yes |
| Permission monotonicity | Property test over RE status × calendar × exposure × Gemini outcome: the state with Gemini is never more permissive than without | Yes |
| Eligibility | M15 only; preferred only; RE result required; only `APPROVED_FOR_MANUAL_REVIEW`, bound and consistent (`ACTIONABLE`), is assessed (U-3 decision); **every** `UNVERIFIED` is excluded, including the empty-`COST_TERMS` pattern (§21.4 S2, S12) and approved-but-unbound results; no code path reads free-text reasons; `REJECTED` excluded; deferred and candidate-only never assessed; `opportunity_id` fallback ids handled | No (pure) |
| Request sources (review) | `actual`/`forecast`/`previous` come from the `CalendarSnapshot`; `event_ref` is deterministic when `source_event_id` is `None`; an oversized request gives `CONTEXT_INPUT_TOO_LARGE` with no call and is never silently truncated | No (pure) |
| Replay storage (review) | `context_shadow` is never present in `self._results`; a replayed result never carries a stale shadow record; an ENFORCE call after a simulated restart (cleared cache) is counted against the caps | Yes |
| Research isolation | H1/H4/D1 members are never submitted; the H4 context field cannot change eligibility, the outcome mapping or the state | No |
| RE authority | No code path writes `re` or `classification`; a guard test asserts `risk_engine.py`/`risk_service.py` remain free of network and `gemini` tokens (existing `tests/test_risk_engine.py:745-758`), and extends the same guard to `context_review.py`, `final_decision.py`, `opportunities.py`, `event_risk.py` | No |
| Identity and references | Mismatched `candidate_ref`; fabricated event or headline refs; headlines present while U-5 is deferred | Yes |
| Staleness and expiry | Unusable calendar in ENFORCE means no call; expired means no call; late responses discarded; resolve uses the post-call clock, giving `PROPOSAL_EXPIRED` | Yes, plus a fake clock |
| Provider failures | Timeout, 429 (with and without `Retry-After`), 401/403 opens the circuit, 5xx then success, retry exhaustion, network error, tool-call or grounding output rejected | Yes |
| Limits | Daily, per-cycle and per-minute caps; exhaustion → `CONTEXT_BUDGET_EXHAUSTED`, never `ALLOW_REVIEW` | Yes |
| Idempotency and duplicates | Replay serves the cache with no second call; the observation count increments; a changed outcome gives a new `cycle_id` (ENFORCE) | Yes |
| Partial cycle failure | An incomplete M15 member gives the existing `CYCLE_INCOMPLETE`; other members' targets are still assessed | Yes |
| Veto/fallback (§9) | A veto never triggers re-coordination or a second RE call within a member (call counters on fake RE and coordinator); a cross-member presentation requires the other opportunity's own RE, calendar and context results | Yes |
| Research store (Design C, §24 item 1; originally v8, superseded) | Dedicated store on temporary directories only; own file name, chain and purpose marker refused when wrong; two-phase attempt and outcome writes; `INCOMPLETE` attempts kept; partial unique index on valid outcomes; no provider call when the store is unavailable; append-only triggers; CHECK constraints (no approval outcomes, shadow never `used_by_resolver`, M15 only); production `MIGRATIONS` unchanged | No |
| Credentials and privacy | Request allow-list (no account, size, SL or TP fields); the key absent from logs, journal, API output, exceptions and the frontend | Yes |
| No periodic requests | Calls only from `DecisionCycleService.run`; no thread, timer or scheduler created; the market-data poll path never reaches the adapter | No |
| No execution side effects | Every result has `execution: "DISABLED"`; no broker write path is reachable | No |
| Frontend | **(§25 DQ-4)** No shadow content appears in any API payload or UI view. (Any future display needs separate approval; it would then be labelled research-only and never rendered as an approval) | Browser harness with a fake API payload |
| Calendar-restricted targets (§25 DQ-3) | ENFORCE makes no call and adds no Gemini code for calendar-restricted targets; SHADOW calls only when the snapshot exists and parses; the state is identical with Gemini on or off for calendar-restricted rows | Yes |
| Cycle budget and limits (§25 DQ-2) | No call starts after the budget is exhausted (`CONTEXT_DEADLINE`); ≤ 2 attempts per key per mode; ≤ 8 calls per cycle; the cache is never consulted as a durable record | Yes, plus a fake clock |
| Response surface (§25 DQ-4) | `context_shadow` is absent from `POST` and `GET` results, `self._results` and `self.last` | Yes |

No real provider requests occur in any test; a network guard fails the test run if the adapter is used without a fake transport.

---

## 16. Implementation stages and approval gates

Each stage needs its own explicit approval. **Approving one stage, or this document, approves nothing else.**

| # | Stage | Scope | Likely files | Tests | Preconditions | Approval | Rollback |
|---|---|---|---|---|---|---|---|
| 1 | Design review | Review this specification | this document only | — | — | Your review | Revise the document |
| 2 | Provider verification (U-8, U-9) | Read official documentation and AI Studio limits; record the facts and dates; confirm no billing account; **no API call** | a verification note (document) | — | Stage 1 | **[AP]** | Document only |
| 3 | Privacy and data use (U-10) | Your decision on Google's terms and the request allow-list | decision record | — | Stage 2 | **[AP]** | — |
| 4 | Evaluation protocol (U-11) | Pre-registration (§14) | protocol document | — | Stage 1 | **[AP]** | Document only |
| 5 | Final-decision change specification (U-12) | Before/after flow, enforce codes, review guard, OFF/SHADOW equivalence proof obligations, regression list | specification document | — | Stage 1 | **[AP]** | Document only |
| 6 | Research-store prototype, Design C (U-13; §24 item 1). *Originally: v8 journal prototype, superseded* | The dedicated store with its own file name, chain and purpose marker; append-only and CHECK constraints; two-phase attempt and outcome writes; partial unique index; on **temporary directories only** | a new store module, new tests (`journal_store.py` unchanged) | Append-only, constraints, purpose-marker refusal, two-phase writes; full regression | Stage 5 | **[AP]** | Revert code; delete temporary directories |
| 7 | Shadow implementation (no network) | `context_review.py`, `adapters/gemini.py` with a fake transport; `DecisionCycleService` optional dependency; configuration keys (mode default `off`); ~~`context_shadow` presentation~~ (superseded by §25 DQ-4: no presentation; internal aggregate status only) | `context_review.py`, `adapters/gemini.py`, `decision_cycle.py`, `config.py`, `application.py`, new tests | §15 (all fake transport); full regression on 3.13.3 and 3.11.8; ruff; independent review | Stages 2-6 | **[AP]** | Mode `off` (default); revert code |
| 8 | Shadow evaluation (live) | Free-tier project, no billing; key in the environment (U-14); calls inside explicit cycles only; run the pre-registered protocol | none (configuration in a local environment only) | Pre-flight checks; non-interference monitoring | Stages 3, 4 and 7; U-7, U-14; U-3 resolved (Option (a), §22). Targets exist only when approved candidates occur, which is not expected while `COST_TERMS` are empty; eligibility is reassessed after Phase 7 acceptance; DQ-6 design approved (§24); creation of the research database separately authorised; billing evidence (§11.2) | **[AP]** (live calls, key, data submission) | Set mode `off`; revoke the key |
| 9 | ENFORCE approval | Decide from the evaluation results; implement `final_decision.py` codes and the guard per stage 5 | `final_decision.py`, `config.py` (`enforce_authorised`), tests | Enforce tests; full regression; independent review | Stage 8 results meet the criteria | **[AP]** separately | Mode `shadow` or `off`; revert code |
| 10 | Live-trial credential setup | Covered by stage 8 for shadow use. Any broader use needs its own decision | — | — | — | **[AP]** | Revoke the key |

Nothing at any stage authorises billing, production journal migration, scheduler activation, deployment or execution.

---

## 17. Outstanding decisions register

| ID | Current status | Already agreed (planning only) | Unresolved | Evidence required | Approver | Blocks stage |
|---|---|---|---|---|---|---|
| U-1 | Direction agreed; roadmap change not authorised | Separate workstream; Phase 6 stays ML | Roadmap placement and sequencing | — | You | Formal roadmap change only |
| U-2 | Direction agreed | Shadow research may precede ML | — | — | You | — |
| U-3 | **RESOLVED (5 Dec 2026): Option (a), approved candidates only** (§5.2, §22) | SHADOW assesses `APPROVED_FOR_MANUAL_REVIEW` only; every `UNVERIFIED` and `REJECTED` is excluded; no free-text or full-result inference of "cost-only"; strict (c) rejected; (b) deferred to a separately scoped RE improvement | None for U-3. Eligibility to be reassessed under the same rule after Phase 7 acceptance | §21 (rationale) | You (decided) | — |
| U-4 | Direction agreed; enforce not authorised | Unavailable → `WAIT` | — | — | You | 9 |
| U-5 | Deferred | No provider | Source selection | Licence, timestamps, history, cost (§12) | You | News stage (not planned) |
| U-6 | Direction agreed; needs approval | `VETO` → `REJECT`, `DELAY` → `WAIT`, that candidate only | Approval of the §9.3 policy | — | You | 9 |
| U-7 | Direction agreed; nothing configured | Free tier, no billing, caps | Verifiable safeguards | Stage 2 evidence | You | 8 |
| U-8 | Requires verification | — | Free-tier quotas and limits | AI Studio values, with date and model | You (or with your authorisation) | 2 → 7, 8 |
| U-9 | Requires verification | — | Request/response format, tool defaults | Official reference | — | 2 → 7 |
| U-10 | Requires explicit approval | — | Acceptance of Google's terms; allow-list approval | §11.1 summary | You | 8 |
| U-11 | Requires a protocol | — | Period, N, metrics, criteria | §14 framework | You | 8 |
| U-12 | Direction agreed; implementation not authorised | Additive, lower-only integration | Change specification | Stage 5 document | You | 9 |
| U-13 | Direction agreed; **form changed by §24 item 1** | Additive store, temporary only until separately authorised | Schema approval for the **Design C** research store (not v8) | §23.1.3, §13 (history) | You | 6 |
| U-14 | Deferred | Environment variable only | Key provisioning | — | You | 8 |
| DQ-1 | **APPROVED (design), §25.1** | §9.3 unchanged, with clarifications; ENFORCE unauthorised | — | — | You (decided) | 9 (implementation) |
| DQ-2 | **PROVISIONAL values and APPROVED rules, §25.2** (and §24) | Timeout, retry, backoff, margin, deadline, attempts, targets, calls, cache, field limits; cycle-budget and usage-cap rules | Circuit-breaker values; usage-cap values and headroom; cycle-budget value; full-body limit | Stage 2 (U-8, U-9) | You | 7 |
| DQ-3 | **APPROVED (design), §25.3**; supersedes the earlier proposal (ENFORCE "yes, when usable") | ENFORCE: no call for calendar-restricted targets; SHADOW: may assess when the snapshot exists and parses | — | — | You (decided) | — |
| DQ-4 | **APPROVED (design), §25.4** | Research store only; no `context_shadow` in responses, `self._results` or `self.last`; internal aggregate status only | Per-assessment API, UI and offline report (separate authorisation); verification of API access controls | — | You | 7 |
| DQ-5 | **APPROVED principles, §25.5**; durations deferred | Nine retention principles | Durations | DQ-9/U-11 period, H, N | You | Beyond temporary experiments |
| DQ-6 | **APPROVED (design), §24 item 1**: Design C; replaces v8; no call without the store | See §24 | Creating the research database (separate authorisation) | §23 | You (decided in part) | 8 |
| DQ-7 | **APPROVED (design), §24 items 2-3**: contract G1-G4; no exactly-once claim; ENFORCE persistence-before-use | See §24 | Model identity (provisional, U-9); attempt cap (provisional, DQ-2); post-call re-evaluation (deferred to stage 5) | §23 | You (decided in part) | 9 (via stage 5) |
| DQ-8 | **APPROVED (design), §24 items 4-5**: selection policy, provenance, size measures | See §24 | ±12 h and 20 events (provisional, pilot); 12 KB (provisional); full-body limit (deferred to stage 2) | §23 | You (decided in part) | 7 |
| DQ-9 | **APPROVED (design), §24 item 6**: protocol skeleton and claim limits (filtering value only) | See §24 | H, N and clustering tolerance (deferred: Phase 7, pilot) | §23 | You (decided in part) | 8 |

---

## 18. Risks and unresolved technical questions

| Risk or question | Effect | Mitigation or next step |
|---|---|---|
| No production journalling of cycles (v7 not installed) | Shadow evaluation on the live backend would have no durable audit trail unless an authorised store exists | Decide whether stage 8 records to a dedicated experimental database, or waits for a separately authorised migration (DQ-6, §13.0); **no migration is proposed here** |
| Few eligible candidates (cycles are manual; coordinator often has no preference) | Slow accrual; an underpowered evaluation | The protocol states the expected cadence; report precision honestly |
| No production candidate is eligible while `COST_TERMS` are empty (U-3 Option (a), §22) | SHADOW and ENFORCE target sets are empty; nothing to evaluate | **Accepted limitation.** Phase 7 (Cost and Risk Intelligence) is intended to address the cost and risk evidence gaps; reassess eligibility under the same rule after Phase 7 acceptance. Eligibility is not weakened |
| ~~`UNVERIFIED` proposals may lack `valid_until_utc` or SL/TP on some RE paths~~ | No longer applicable: `UNVERIFIED` is excluded (U-3, §22); §21.3 records the paths | — |
| **(review)** Process-local cache and replay store | Repeat calls after a restart; ENFORCE outcomes can differ on an identical replay | Caps; durable store (DQ-6); DQ-7 |
| **(review)** Model-chosen groups in the evaluation | A difference may reflect calendar density, not added value | Calendar-only and permutation baselines; stratification (§14) |
| Exact market-state field paths in the analysis envelope **[A]** | Request builder detail | Fix in stage 5 from `market_analysis.py` |
| Provider format, tool defaults and free-tier quotas **[UPV]** | Adapter correctness; caps | Stage 2 (U-8, U-9) |
| Model churn and routing | Results not comparable over time | Record the model id and version; segment the analysis |
| Non-determinism | The same request can give different outcomes | Cache within validity; repeat-consistency measure |
| Latency inside the cycle lock | Slower responses; queued cycles wait | Bounded deadline; at most 4 targets; SHADOW can be disabled instantly (`off`) |
| Little value without news (U-5) | Weak or null evaluation result | State the limitation; do not over-interpret |
| Free-tier data use (U-10) | Content readable by human reviewers | Allow-listed public data only; no submission before approval |
| Cross-member presentation after a veto (§9) | A different pair may be presented | Recommended as safe (independent checks); measure the frequency in shadow |

---

## 19. Final recommendation

1. **Review and approve this specification as a design baseline only** (stage 1). It authorises nothing else.
2. Next, in order and each separately approved: provider verification (U-8, U-9, no API calls), the evaluation protocol (U-11), and the final-decision change specification (U-12). Then your decision on Google's terms (U-10).
3. Adopt the **verified insertion points**:
   - SHADOW **after** resolution, identity, the authoritative journal write and replay-store insertion, ~~isolated in its own response key (never stored in `self._results`) and a staged store (§13.0: none durable in production)~~ **(superseded: §24 item 1, §25 DQ-4)**: individual assessments are stored only in the Design C research store, with no response key;
   - ENFORCE (later, if ever) between the calendar assessment and resolution, with a fresh clock reading.
4. Adopt the **veto policy of §9.3**: no fallback within a member (no re-selection, no second RE call); unchanged resolver semantics across members, where every opportunity must independently pass the coordinator, the RE, the calendar and its own context assessment.
5. Keep OFF as the default; free tier only with no billing; no news provider until U-5; no production migration; execution DISABLED.
6. U-3 is resolved: Option (a), approved candidates only (§22). Before stage 8, decide DQ-6 (durable experimental store) and DQ-9 (evaluation controls), and obtain the no-call pilot evidence of how often eligible candidates occur.

---

### Completion record (this task)

- **Created:** `docs/PHASE_6_GEMINI_IMPLEMENTATION_DESIGN.md` only. The investigation report and both addenda were not altered.
- **No changes to:** source, tests, configuration, `.env` files, journal schema, frontend or roadmap.
- **No provider interaction:** no API or Gemini request was made, and no credentials were created or used.
- **No Git commands.** No services, schedulers or runtime settings were changed. No migration occurred.
- **Unresolved from code inspection:**
  - whether cost-only `UNVERIFIED` proposals carry `valid_until_utc` and SL/TP;
  - the exact market-state field paths in the analysis envelope;
  - the durable audit store for a live shadow evaluation, given that v7 is not installed in production.

Original design status (superseded by §20): `DESIGN COMPLETE — AWAITING USER REVIEW — NO IMPLEMENTATION AUTHORISED`

---

## 20. Independent review record (5 December 2026)

**Verdict:** PASS WITH DOCUMENTATION CORRECTIONS. The accepted R4/R5 architecture is unchanged. The verified insertion points, the veto policy and the lower-only mapping are sound. Several statements were materially wrong or incomplete; they have been corrected in place and marked **(review)**. U-3 eligibility, the durable shadow store and the evaluation controls remain unresolved, and they block stages 7 and 8, not stage 1.

**Method:**
- read-only inspection of `decision_cycle.py`, `opportunities.py`, `final_decision.py`, `event_risk.py`, `risk_engine.py`, `adapters/economic_calendar.py`, `journal_store.py` and `web/modules/decision_cycle.js`;
- two in-memory runs of the synthetic fixture `tests/r45_fixtures.py` (one M15 buy, empty and full cost terms): no network, journal, file writes, provider calls or configuration changes;
- no test suite was run, because no code was changed.

**Material corrections:**

| # | Section | Defect | Correction |
|---|---|---|---|
| R-1 | §5.2, §8.1, §15, §17 U-3, §18 | The "all unverified items in area `costs`" rule never matches. Empty `COST_TERMS` also leaves `per_trade_risk`, `daily_risk` and `margin` unverified, and the link is free text only. As written, SHADOW would assess nothing | Marked unresolved; options (a)/(b)/(c) and the evidence required; no workaround adopted |
| R-2 | §2.4, §4.1, §5.2, §13.1, §14 | The design assumed RE details (validations, SL/TP) were available from the result. Only `_re_view` is in the result and in v7 | The full RE result comes from `rows`; `evaluation_levels` is stored for labelling only. SL/TP and `valid_until_utc` were verified for one fixture |
| R-3 | §6.2 | `actual`/`forecast`/`previous` were sourced from the calendar view, which does not carry them | Sourced from the `CalendarSnapshot`; deterministic `event_ref`, because `source_event_id` is optional |
| R-4 | §6.2, §10 | "Oldest events dropped" was a silent truncation that could remove the most relevant release | Deterministic selection; otherwise `CONTEXT_INPUT_TOO_LARGE` with no call (fail closed) |
| R-5 | §4.3 | The shadow placement would have put `context_shadow` into `self._results`, so replays would return stale shadow records | Attached to the response copy after storage; `self.last` is DQ-4. *(Superseded by §25 DQ-4: nothing is attached to any response; research store only.)* |
| R-6 | §2.1, §4.2, §4.3, §11.2 | The cache and replay store are process-local; the implications for restarts were not stated | Stated: repeat calls after a restart; ENFORCE replay is sound only within a process; daily cap rebuild; DQ-7 |
| R-7 | §4.2 | "The fresh clock reading" was presented as sufficient | It covers expiry; calendar windows are unaffected by delay; freshness and exposure age are not re-evaluated (DQ-7) |
| R-8 | §13.0, §13.1, §8.1 | v8 "separate from v7" but built on v7; the FK wording was ambiguous; a durable live trail was implied | v8 requires v7; separate tables and transaction; deliberately no FK (FKs are enforced); no durable trail exists; DQ-6 |
| R-9 | §7.1 | The schema keyword list was labelled [PV] | Relabelled [UPV]; local validation is authoritative |
| R-10 | §11.2 | "No billing account" was presented as the safeguard | Additional [UPV] safeguards and evidence required |
| R-11 | §14 | The model chooses the groups; no baselines, clustering, horizon, tie rule or sample realism; signal and value were conflated | Calendar-only and permutation baselines, clustering, labelling rules, no-call pilot, and the limits of what a result shows (DQ-9) |
| R-12 | §17 DQ-3 | The unusable-calendar case was ambiguous | No call when the calendar is unusable; call only for event-window restrictions on a usable calendar |

**Checked and found sound (no change):**
- SHADOW runs after resolution and recording.
- ENFORCE cannot bypass the RE (no mapping to `classification`, `actionable` or `re`).
- Monotonicity: unknown codes fail closed to `WAIT` (`final_decision.py:249-261`).
- `ALLOW_REVIEW` maps to no restriction.
- The veto scope (§9.3) is consistent with the existing cross-member resolver.
- Eligibility is M15 and preferred only, re-derived.
- The [PV]/[UPV] provider labels other than R-9 were not upgraded.
- All [AP] decisions are retained.

**Unresolved (evidence required):**
- U-3 eligibility (§5.2). *Since resolved: Option (a), §22;*
- `UNVERIFIED` proposal completeness on every RE path (fixtures);
- market-state field paths (§6.2 [A]);
- the eligible-candidate frequency (no-call pilot);
- provider schema support, quotas and billing safeguards (stage 2, [UPV]);
- DQ-6 to DQ-9.

**Scope of this review:** only this file was modified. No source, tests, fixtures, configuration, `.env`, schema, migrations, frontend, roadmap, or the investigation report or its addenda were changed. No Gemini or API request was made, no key or billing was touched, no service, scheduler or database was changed, and no Git command was run. **This review does not constitute approval.**

**DESIGN REVIEW COMPLETE — AWAITING USER APPROVAL — NO IMPLEMENTATION AUTHORISED.**

---

## 21. Investigation addendum: U-3 shadow eligibility and Risk Engine proposals (5 December 2026)

**Purpose:** to answer the technical questions behind U-3 (§5.2 and §17) from the code and from in-memory experiments, and to evaluate the three recorded options (a), (b) and (c). *Decision recorded after this investigation: **Option (a) adopted** (§22). This section is kept unchanged below as the rationale.* **No option is implemented or approved here.** The verdict was **PARTIALLY RESOLVED**: the technical facts are established, but no option currently delivers "cost-only `UNVERIFIED`" safely, and the choice remains yours.

### 21.1 Files and functions inspected [V]

| File | Functions (lines) |
|---|---|
| `src/johanna/risk_engine.py` | `_Result` (`357-420`: `check` `395-406`, `status` `408-415`); `plan_trade` (`423-472`); `_account` (`473-551`); `_instrument` (`552-648`); `_setup` (`649-739`); `_strategy_setup` (`1011-1069`); `_daily` (`1070-1185`); `_construct` (`1241-1371`); `_proposal_view` (`1398-1435`); `_price_money` (`1469-1506`); `_size` (`1507-1685`); `_cost_components` (`1686-1820`); `_net_gate` (`1822-1874`); `_swap_cost` (`1876-1962`); `_broker` (`1964-2031`); `finalise` (`2032-2081`); `_final_budget` (`2082-2136`); `_margin` (`2137-2227`) |
| `src/johanna/risk_service.py` | `assess` (`91-119`); `_evaluate` (`121-175`; calculator requests only when the plan has them, `161-166`) |
| `src/johanna/decision_cycle.py` | `_member` (`407-443`; the RE call at `432-443`); `_run` (`464-528`) |
| `src/johanna/opportunities.py` | `re_binding` (`263-284`); `_re_view` (`287-309`); `member_opportunities` (`312-383`); `classify_opportunity` (`386-417`) |
| `src/johanna/decision_journal.py` | `risk_record`, normalised Phase 4 evidence (`299-365`; check ids and statuses only, no free text) |
| `src/johanna/journal_store.py` | v6 `risk_assessment` (`106-118`); `shadow_intent` (`SCHEMA_V4`; timeframe CHECK `IN ('H1','H4','D1')`) |
| Tests and fixtures (read only, used in memory) | `tests/r45_fixtures.py` (`build`, `buy`, `M15`); `tests/risk_fixtures.py` (`synthetic_terms`, `negative_swap`, `pinned_fake`); `tests/fake_mt5.py` (`failing_reads`, `account_missing`, `calc_hook`, `account`) |

### 21.2 Traced path: a preferred M15 candidate through the RE [V]

1. **Gate to the RE:** `_member` calls `RiskService.assess(..., strategy_id=preferred)` only when the coordinator's final state is `CANDIDATE_FOR_PHASE4_REVIEW` and a preferred strategy exists (`decision_cycle.py:432-443`). An exception gives `re: None` and `re_error`; the opportunity is then `CANDIDATE_ONLY` with no RE view (experiment S10).
2. **Inputs (`plan_trade`, `risk_engine.py:423-436`):**
   - `_account`, `_instrument`, `_setup` and `_daily` always run.
   - If the account, instrument or setup is unusable, the plan returns at **line 432**. No construction takes place, the later areas stay `not_evaluated`, and the status is `UNVERIFIED` or `REJECTED`.
   - `_daily` problems (`daily_risk/*`) do **not** stop the plan.
3. **Construction (`_construct`):**
   - ATR unusable → `construction/atr` unverified, and it returns **before** the proposal exists (`1254`).
   - Otherwise the proposal is created at **line 1334** (`_proposal_view`). It contains `entry_price`, `stop_loss`, `take_profit` and `valid_until_utc` = candle `as_of` + one timeframe (`1405-1417`).
   - Later construction failures (`stop_direction`, `target_direction`, `reward_risk`) are rejections, but they leave the proposal in place.
4. **Money (`_price_money`):** a currency conversion or method disagreement gives `per_trade_risk/conversion` or `methods_agree` unverified and returns. The proposal exists, but costs, sizing, broker and margin are not evaluated.
5. **Costs (`_cost_components`, `_net_gate`):**
   - Commission and slippage need current verified evidence from `COST_TERMS`.
   - Swap needs a live MT5 rate in a convertible mode and, when it is a cost, an approved holding period from `COST_TERMS` plus a verified triple-swap day (`1876-1962`).
   - Anything missing → `established = False` → `costs/net_reward_risk` unverified (`1839-1846`).
6. **Sizing (`_size`):** price-only rejections are still applied when costs are missing: allowance exhausted → `daily_risk/allowance` failed; below the broker minimum → `per_trade_risk/volume_minimum` failed (`1607-1621`). Then, **only** when costs are not established (`1623-1636`), it records `per_trade_risk/limit` unverified and `daily_risk/limit` unverified.
7. **Broker (`_broker`):** runs before the margin gate, so broker checks are evaluated even when costs are missing.
8. **Margin gate (`plan_trade`, `447-454`):** when sizing is not verified (which happens only when costs are not established), it records `margin/margin_volume` unverified and returns **without calculator requests**.
9. **`finalise`:** with no calculator requests, it returns at **line 2039**. The **MT5 profit calculator reconciliation, the final budget, the daily final limit, the margin calculator, margin reconciliation, free margin and margin level are never evaluated.**
10. **Status (`_Result.status`, `408-415`):** any rejection → `REJECTED`; any unverified item → `UNVERIFIED`; any mandatory area not `passed` → `UNVERIFIED`.
11. **Summary (`_re_view`, `opportunities.py:287-309`):** status, version, `proposal_ref` (= `setup.setup_id`), `evaluated_at_utc`, `valid_until_utc`, gross and net ratios, net status, and the rejection and unverified lists **with `area`, `id` and free-text `reason`**. It does **not** include `validations`, cost component statuses, sizing status, SL, TP, entry or `strategy_authorisation`.
12. **Classification:** `REJECTED` → `REJECTED_RESEARCH`; any non-approved status → `UNVERIFIED_RESEARCH`. For non-approved results, binding problems are appended to the reasons but do **not** block, so `UNVERIFIED_RESEARCH` can be unbound (experiment S9: "RE assessed another strategy").
13. **Persistence and replay:**
   - The full result exists only in `rows` during `_run`.
   - v7 (not installed in production) stores the opportunity record, with the summary view only.
   - `self._results` stores the response, with the summary only.
   - **On the replay path the RE has been re-run in the same request** (`_run` always evaluates before the replay check), so a future SHADOW step would have a fresh full result on replay as well as on a new cycle.
   - The P5.1 decision journal (v6) persists a normalised evidence record (validations, unverified and rejection `area`/`id`, `costs_status`, `slippage_status`, `sizing_status`, no free text; `decision_journal.py:299-365`). The decision cycle does not write to it.

### 21.3 UNVERIFIED classification [V from code; experiments cited]

Categories: **CM** cost information genuinely missing; **CD** risk calculation not completed because costs are missing (a dependent consequence); **IR** independent risk gap; **MD** market or account information missing; **IP** invalid or incomplete proposal; **EX** internal error.

| # | Trigger (code) | Areas marked | Proposal? | `valid_until`, entry, SL, TP | Cost dependency | Structured evidence of cause | Category | SHADOW suitability |
|---|---|---|---|---|---|---|---|---|
| U1 | Commission or slippage evidence absent or unusable in `COST_TERMS` (`_cost_components`) | `costs/net_reward_risk` | Yes | Yes (S2) | Is the cause | `costs.commission.status`, `costs.slippage.status` (full result; also in P5.1 evidence) | CM | Research-only candidate, **but see the masking in U5** |
| U2 | Swap is a cost and the holding period is not approved in `COST_TERMS` (`_swap_cost`) | as U1 | Yes | Yes (S5) | Is the cause | `costs.swap.status = unverified`; the **reason is free text only** | CM | As U1 |
| U3 | Swap rate not finite, or mode not convertible, or triple-swap day not verified (`_swap_cost`) | as U1 | Yes | Yes (S4b) | **Broker data**, not `COST_TERMS` | `costs.swap.status = unverified`; the reason is free text only. **Indistinguishable from U2 without text** | MD (surfacing as costs) | Not separable from U2 structurally |
| U4 | Costs not established → `per_trade_risk/limit`, `daily_risk/limit` (`1623-1636`), `margin/margin_volume` (`447-454`) | `per_trade_risk`, `daily_risk`, `margin` | Yes | Yes | **Purely dependent.** Each of these three (area, id) pairs is emitted at exactly one site, and only when costs are not established | (area, id) pairs plus `sizing.status = unverified`; no explicit "blocked by costs" field | CD | Dependent; not independently meaningful |
| U5 | Checks **skipped** because of U4: MT5 profit calculator, final budget, daily final limit, margin calculator, margin reconciliation, free margin, margin level (`454`, `2039`) | none (not recorded) | Yes | Yes | Not evaluated | **None.** Absent checks are not recorded as "not evaluated because of costs" | Masked IR | **Unsafe:** an independent failure is hidden (S12 vs S11, S7b vs S6b) |
| U6 | Daily-risk inputs: exposure, provenance, trading day, deals, reference capital, open risk (`_daily`, `1096-1165`) | `daily_risk/<id>` | Yes | Yes (S3) | Independent | (area, id) | IR / MD | Must be excluded |
| U7 | Money conversion or methods disagree (`_price_money`, `1480, 1491`) | `per_trade_risk/conversion`, `methods_agree` | Yes | Yes (code) | Independent; costs then `not_evaluated` | (area, id) | IR | Exclude |
| U8 | MT5 calculators unavailable or disagreeing (`finalise`, `2047-2069`) | `per_trade_risk/mt5_profit_calculator`, `margin/mt5_margin_calculator` | Yes | Yes (S6b) | Independent (reached only with costs established) | (area, id) | IR | Exclude |
| U9 | Margin calculator or reconciliation (`_margin`, `2171, 2181`) | `margin/*` | Yes | Yes (code) | Independent | (area, id) | IR | Exclude |
| U10 | Account, instrument or quote missing, stale or unverified (`_account`, `_instrument`) | `data/<id>`; later areas `not_evaluated` | **No** (returns at `432`) | No (S4, S8b) | Independent | (area, id) | MD | Exclude (no proposal) |
| U11 | Analysis missing or stale; strategy candidate unverified (`_setup`, `_strategy_setup`) | `data/analysis*`, `data/strategy_candidate` | **No** | No (S9; also unbound) | Independent | (area, id) | MD / IP | Exclude |
| U12 | ATR unusable (`_construct`, `1254`) | `construction/atr` | **No** (before `1334`) | No (code) | Independent | (area, id) | IP | Exclude |
| U13 | A mandatory area left `not_evaluated` with an empty unverified list (`status`, `412-413`) | none listed | Depends on the stop point | Depends | Unknown | Only via `validations` (full result) | IP | Exclude |
| U14 | RE exception (`decision_cycle.py:437-439`) | — (`re: None`) | No | No (S10) | — | `re_error` (text) | EX | Exclude |

**Key structural facts:**
- **Dependent unverified items.** `per_trade_risk/limit`, `daily_risk/limit` and `margin/margin_volume` as *unverified* are produced only by the costs-not-established branch [V: the only emission sites are `1628`, `1629` and `448`]. They are therefore identifiable from structured (area, id) pairs without reading text. This identification depends on the code, not on any declared contract, so it would need guard tests to stay true.
- **Masking.** When costs are not established, seven downstream checks are skipped and nothing records that they were skipped. A candidate that would be `REJECTED` with costs (S11: `margin/free_margin` failed) is **byte-for-byte identical in its structured fields** to a clean costs-only case (S12 = S2). "Unverified only because of costs" is therefore **not observable** from the current RE result: it is not merely unproven.
- **Cost causes.** "Costs not established" does not mean "`COST_TERMS` empty": broker swap data (U3) produces the same structured pattern as missing evidence (U1, U2).

### 21.4 In-memory experiments [V]

**Method:**
- a script in the session scratchpad (outside the repository), using `tests/r45_fixtures.build` with the fake broker, `StubCalendar` and `FixedClock(2026-11-18T12:00:30Z)`;
- one EURUSD M15 buy member;
- `journal=None`;
- no network, Gemini, MT5, database or file writes in the project;
- no production code changed; failures were injected only through the fake's existing test hooks.

| # | Scenario | Full RE status | Unverified (area/id) | Rejections | Proposal (entry/SL/TP/`valid_until`) | Opportunity class | Cycle state |
|---|---|---|---|---|---|---|---|
| S1 | Complete synthetic cost terms | `APPROVED_FOR_MANUAL_REVIEW` | — | — | yes / yes / yes / `12:15:00Z` | `ACTIONABLE` | `REVIEW_MANUAL` |
| **S2** | **Empty `COST_TERMS` (production)** | `UNVERIFIED` | `costs/net_reward_risk`, `per_trade_risk/limit`, `daily_risk/limit`, `margin/margin_volume` | — | yes / yes / yes / `12:15:00Z` | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S3 | Empty + exposure read failing | `UNVERIFIED` | `daily_risk/exposure` + the four S2 items | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S4 | Complete + swap rate NaN | `UNVERIFIED` | `data/instrument_verified` (caught at the instrument stage, not the swap stage) | — | **no** | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S4b | Complete + negative swap in an unconvertible mode | `UNVERIFIED` | the four S2 items (commission verified, slippage bounded, **swap unverified**) | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S5 | Commission and slippage verified, holding not approved, negative swap | `UNVERIFIED` | the four S2 items (swap unverified) | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S6 | Complete + `failing_reads` on the calculators | `APPROVED_FOR_MANUAL_REVIEW` | — (the fake's `failing_reads` does not cover the calculators: **scenario not reproduced**) | — | yes | `ACTIONABLE` | `REVIEW_MANUAL` |
| S6b | Complete + profit calculator disagreeing (×3) | `UNVERIFIED` | `per_trade_risk/mt5_profit_calculator` | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S7b | Empty + the same calculator disagreement | `UNVERIFIED` | the four S2 items only (**the disagreement is never evaluated**) | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S8 | `failing_reads` on `account_info` | as S2 (the fake's hook does not cover `account_info`: **not reproduced**) | | | | | |
| S8b | Account equity not supplied | `UNVERIFIED` | `data/account_fields`, `daily_risk/exposure_provenance` | — | **no** | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S9 | Analysis candle 3 h old | `UNVERIFIED` | `data/analysis_fresh` | — | **no**; binding: "RE assessed another strategy" | `UNVERIFIED_RESEARCH` | `NO_TRADE` |
| S10 | `RiskService.assess` raises (patched in memory) | — (`re: None`, `re_error`) | — | — | **no** | `CANDIDATE_ONLY` | `NO_TRADE` |
| **S11** | Complete + insufficient free margin (leverage 1) | **`REJECTED`** | — | `margin/free_margin` | yes | `REJECTED_RESEARCH` | `NO_TRADE` |
| **S12** | **Empty + the same insufficient free margin** | **`UNVERIFIED`** | **the four S2 items: identical to S2** | — | yes | `UNVERIFIED_RESEARCH` | `NO_TRADE` |

**Required fixtures not reproduced, and why:**
- **"Expired proposal":** at RE level, staleness surfaces as `data/analysis_fresh` (S9). Expiry of a constructed proposal is enforced only by the resolver for `ACTIONABLE` rows (`final_decision.py:127, 163`), so it does not apply to `UNVERIFIED`. Reproducing it would mean advancing the clock between the RE and resolution, which the existing interfaces do not expose without patching `_run`. It was not attempted.
- **Account unavailable through `failing_reads`:** the fake hook does not cover `account_info`; S8b reproduces missing account information instead.
- **Calculator unavailability through `failing_reads`:** not covered by the hook; S6b reproduces a calculator disagreement instead.

**Full result versus summary (every scenario with an RE result):**
- the summary's unverified (area, id) list equals the full result's;
- the summary's `valid_until_utc` equals the full proposal's;
- `proposal_ref` equals `setup.setup_id`;
- `opportunity_id == candidate_id`.

The same candidate can therefore be matched reliably across both representations by `opportunity_id` plus `proposal_ref`, with binding checked through `re_binding` on the full result. **Only the full result** carries `validations`, cost component statuses, `sizing.status`, entry, SL, TP and `strategy_authorisation`.

### 21.5 Evaluation of the three recorded U-3 options

| Criterion | **(a)** `APPROVED_FOR_MANUAL_REVIEW` only | **(b)** RE change adding structured cause metadata | **(c)** rule on the full RE result (as recorded in §5.2) |
|---|---|---|---|
| Technically possible now | Yes | No: needs an RE change | Yes |
| Requires an RE change | No | **Yes** (separate review, outside this workstream) | No |
| New structured metadata | No | Yes. To be useful, it must also **record skipped checks** ("not evaluated: blocked by costs"), not just tag the dependent items | No |
| Retains or exposes the full proposal | Only for evaluation labels (§13.1 `evaluation_levels`) | Same | Yes: must read `rows` (validations, costs, sizing, proposal) |
| Can misclassify independent failures as cost-only | No | Yes, unless the skipped checks are actually evaluated (for example, a price-only margin check); metadata alone cannot reveal a masked outcome | **Yes, demonstrated.** As written, S3 (independent `daily_risk/exposure`) is accepted, because `daily_risk` is in the allowed area set. Even a strict variant cannot exclude S12 or S7b (masked failures) |
| RE stays the final authority | Yes | Yes, if approved as an RE change | Yes (read-only) |
| Research-only without implying approval | Yes, but these candidates are ENFORCE targets anyway | Possible, with labelling | Possible, with labelling |
| Deterministic tests | Yes | Yes | Yes for the rule. **No** test can make it prove cost-only causation |
| New persistence or replay requirement | Durable store (DQ-6) for evaluation | Same, plus RE journal evidence changes | Same, plus `evaluation_levels` |
| Production targets while `COST_TERMS` are empty | **None** | Depends on the RE change | Some (frequency unknown, §21.7) |
| Main advantage | Safe; no new semantics | The only path to a faithful "blocked by costs" signal | Usable now, with no code changes outside the review module |
| Main risk | The research workstream has nothing to assess until costs are verified | Scope creep into the RE; it does not remove masking unless checks are run | Assesses a population that includes candidates the RE would reject; easily mislabelled as "cost-only" |

**A narrower reading of (c), recorded for completeness and not a new option:** status `UNVERIFIED`; no rejections; `data`, `construction` and `broker` validations `passed`; the unverified (area, id) set **exactly equals** {`costs/net_reward_risk`, `per_trade_risk/limit`, `daily_risk/limit`, `margin/margin_volume`}; `sizing.status = unverified`; a complete proposal; `re_binding` empty.
- It excludes S3, S6b, S8b and S9, and it uses no free text.
- It still **includes S4b (broker swap data) and S12 (a masked free-margin rejection)**.
- So it defines the population "**costs not established; downstream risk checks not evaluated**", not "cost-only `UNVERIFIED`".

### 21.6 Minimum safe evidence contract [P]

A future SHADOW eligibility decision would need, from structured fields only:

| Need | Available today (full result) | Gap |
|---|---|---|
| RE status | `status` | — |
| Per-area status | `validations[area].status` | — |
| Per-check outcome codes | `validations[area].checks[*].id/outcome` | The detail is free text (never used) |
| Direct vs dependent cost unverification | Inferable only from the code-coupled (area, id) pairs | **No declared field**; an RE change (option b) would declare it |
| **Checks skipped because costs are missing** | **Not recorded** | **Blocking gap**: masked independent failures (§21.3, U5) |
| Cost component status | `costs.commission/swap/slippage.status` | The reason for swap unverification (`COST_TERMS` vs broker data) is free text only |
| Proposal identity | `opportunity_id`, `setup.setup_id`, `strategy_authorisation`, `re_binding` | — |
| Proposal expiry | `proposal.valid_until_utc` | — |
| Proposal completeness | `proposal.entry_price/stop_loss/take_profit/valid_until_utc` | — |
| Independent checks passed, failed or not evaluated | Passed and failed: yes. Not evaluated: only as absent check ids | Absence is not declared |

**Never sent to Gemini:** account amounts, equity, volume, sizing, margin, SL, TP and entry (unchanged from §6.1). The contract is used **locally** for eligibility and evaluation only.

**Fail-closed rule [P]:** if any required field is missing, malformed or ambiguous, the candidate is not eligible. Because the "skipped checks" field does not exist, **every costs-not-established candidate is ambiguous under the strict reading of §8 of the task brief**, and so it must be excluded from any claim of "cost-only" eligibility.

### 21.7 Eligibility frequency: known, unknown and how to measure [V/P]

- **Known [V]:**
  - With production `COST_TERMS` empty, **no candidate can be `APPROVED_FOR_MANUAL_REVIEW`**. Option (a), and every ENFORCE target set, is therefore empty, structurally.
  - Under (c) or its narrower reading, eligibility requires, in order: a complete M15 member; the coordinator final state `CANDIDATE_FOR_PHASE4_REVIEW` with a preference; an RE result; a constructed proposal; binding; and the costs-not-established pattern.
- **Unknown:** the production rate at every one of those stages. **No decision-cycle data is persisted in production** (v7 is not installed). The production `shadow_intent` table is H1/H4/D1-only by CHECK, so it cannot measure M15. The P5.1 `risk_assessment` evidence records the structured fields needed, but whether it contains M15 decision-cycle-equivalent rows, and how they were produced, is **unverified [A]**: querying it needs a database connection, which this task does not permit. **No rate is inferred from the synthetic fixtures.**
- **Safe prospective method [P] [AP]: a no-call pilot.** Inside each explicitly requested cycle, after the authoritative result, compute eligibility locally (no provider, no network) and count, per member:
  - (1) complete M15 members;
  - (2) coordinator-preferred candidates (`CANDIDATE_FOR_PHASE4_REVIEW` with a preference);
  - (3) candidates reaching the RE (`re` not None);
  - (4) candidates with a complete proposal;
  - (5) `APPROVED_FOR_MANUAL_REVIEW`;
  - (6) the narrower (c) pattern (costs not established, nothing else);
  - (7) `UNVERIFIED` with independent gaps (any other unverified id);
  - (8) `REJECTED`;
  - (9) exclusions by calendar, expiry, binding or `CANDIDATE_ONLY`/`re_error`.

  Record only ids, statuses, (area, id) pairs, cost component statuses and timestamps, with no amounts. **This requires code in the decision cycle and a durable store (DQ-6), so it is itself an implementation stage needing approval.** Without a store, counts are lost on restart.

### 21.8 Invariant check

| Invariant | (a) | (b) | (c) |
|---|---|---|---|
| RE authoritative; `UNVERIFIED` never becomes approval | Kept | Kept (RE change reviewed separately) | Kept (read-only) |
| SHADOW never affects state, ranking, selection or execution | Kept (§4.3) | Kept | Kept |
| Research eligibility distinguishable from actionable eligibility | Not needed | Needs a label | **Needs a distinct label** (for example, `research_population = "COSTS_NOT_ESTABLISHED"`), never "cost-only" or "eligible for review" |
| No free-text parsing | Kept | Kept | Kept (narrower reading) |
| Ambiguous evidence fails closed | Kept | Kept if skipped checks are declared | **Not met for the masking ambiguity**: the population knowingly includes candidates the RE would reject |
| R4/R5 behaviour unchanged | Kept | Kept for the decision path; RE output gains fields | Kept |

### 21.9 Remaining unresolved questions

1. Whether you accept a research population that **knowingly includes masked independent failures** (S12), labelled "costs not established", for a **contextual** (not risk) research signal. **[AP]**
2. Whether an RE change under option (b) should be proposed separately. To be meaningful, it would have to declare skipped checks, and ideally evaluate price-only margin and calculator checks. **[AP]** (outside this workstream)
3. Whether the P5.1 `risk_assessment` records may be inspected read-only to estimate frequency (needs a separate authorisation for a database connection). **[AP]**
4. Authorisation of the no-call pilot as an implementation stage, with a durable store (DQ-6). **[AP]**
5. Unreproduced scenarios: the resolver-level expiry of an `UNVERIFIED` proposal (not applicable by design); account and calculator unavailability through the existing fake hooks (substituted with S8b and S6b).

### 21.10 Recommended disposition [P] [AP]

**U-3 cannot be resolved as "cost-only `UNVERIFIED`" without an RE change.** The category is not observable: missing costs suppress seven independent downstream checks without recording them (S11 vs S12). Option (c) as written also admits independent daily-risk gaps (S3).

Recommendation, for your decision:
1. **Adopt (a) as the default eligibility** (`APPROVED_FOR_MANUAL_REVIEW` only). It is safe and needs no change. Accept explicitly that SHADOW has **no production targets** until verified cost terms exist.
2. **Do not adopt (c) as worded.** If research volume is wanted before costs are verified, the only defensible variant is the narrower reading of (c) (§21.5). It must be relabelled `COSTS_NOT_ESTABLISHED`, never "cost-only". It requires your explicit acceptance of the masking limitation (§21.9 item 1), guard tests pinning the three dependent (area, id) emission sites, and evaluation reporting that keeps this population separate from approved candidates. **[AP]**
3. **Treat (b) as the only route to a faithful signal,** to be raised as a separate RE proposal if wanted. It is not part of this workstream.
4. Before any of these produces evaluation data: DQ-6 (durable store) and the no-call pilot (§21.7).

**Register update (at the time of this investigation):** U-3 stayed unresolved pending your choice; it has since been resolved as Option (a) (§22). The technical questions in its evidence column are answered by this addendum.

**Scope of this investigation:**
- Only this file was modified.
- No source, tests, fixtures, configuration, `.env`, schemas, migrations, frontend, roadmap, or the investigation report or its addenda were changed.
- The experiments ran in memory from a scratchpad script outside the repository.
- No Gemini, API, network, MT5, broker or database connection was made, no key or billing was touched, no runtime setting was changed, and no Git command was run.

**U-3 INVESTIGATION COMPLETE — AWAITING USER DECISION — NO IMPLEMENTATION AUTHORISED.**

---

## 22. Decision record: U-3 RESOLVED, Option (a) (5 December 2026)

**Authority:** your decision, as communicated in the task instructing this record, to adopt **Option (a): approved candidates only**. The evidence and options are in §21, which is kept unchanged as the rationale.

### 22.1 Authoritative rules

1. Gemini SHADOW may assess **only** candidates whose Risk Engine status is `APPROVED_FOR_MANUAL_REVIEW`. Under the existing fail-closed rule (§5.2), an approved result must also be bound and consistent, which means classified `ACTIONABLE` on M15.
2. `UNVERIFIED` candidates are **excluded** from Gemini assessment, including candidates that appear to be unverified only because cost information is missing.
3. `REJECTED` candidates are **excluded**.
4. **No** free-text reason parsing, and **no** inference from the current full internal Risk Engine result, may be used to classify a candidate as "cost-only `UNVERIFIED`".
5. The strict interpretation of Option (c), labelled "costs not established", is **rejected**: missing cost information can conceal independent risk failures, including margin and daily-risk failures (§21.3; §21.4 S11 vs S12, S3).
6. Option (b), structured Risk Engine evidence that accounts for skipped checks, is **deferred** to a separately scoped Risk Engine improvement.
7. **No Risk Engine changes are authorised** by this decision.

### 22.2 Consequences

- With the current empty `COST_TERMS`, there may be **no production Gemini SHADOW targets**. This is an **accepted limitation**, not a reason to weaken eligibility.
- **Phase 7 (Cost and Risk Intelligence)** is intended to address the cost and risk evidence gaps after the Gemini integration foundation. Phase 7 is a **subsequent phase; it has not been started or accepted**.
- After Phase 7 is accepted, Gemini eligibility must be **reassessed using the approved-candidates-only rule**.
- Phase 7 acceptance does **not** automatically authorise live Gemini calls.
- **Live SHADOW evaluation remains blocked** until each of the following is separately approved:
  - durable audit storage (DQ-6, §13.0);
  - privacy approval (U-10);
  - provider verification (U-8, U-9);
  - the evaluation protocol (U-11, DQ-9).
- **ENFORCE** remains a separate future decision requiring your explicit approval (stage 9).

### 22.3 What this decision does not change

- The accepted R4/R5 architecture and decisions.
- The Risk Engine's authority.
- M15-only decision eligibility; H1, H4 and D1 remain research-only, and H4 is context for M15 only.
- Gemini's restriction-only role.
- OFF as the default mode.
- The prohibition on automatic execution and on background decision cycles.
- The two insertion points (§4.2, §4.3). No inconsistency required a change.

### 22.4 Sections updated for consistency

- **Header:** a decision line.
- **§5.2:** eligibility rule, exclusions and SL/TP note; the review evidence is kept as background.
- **§6.2:** `re_status` and `calendar.deterministic_result`.
- **§8.1:** the `UNVERIFIED` row.
- **§13.1:** the `re_status` CHECK.
- **§14:** strata and outcome labelling.
- **§15:** the eligibility tests.
- **§16:** stage 8 preconditions.
- **§17:** the U-3 row.
- **§18:** risk rows.
- **§19:** item 6.
- **§20 and §21:** notes only; the content is preserved.

### 22.5 Still unresolved (unchanged by this decision)

- **Decisions:** DQ-1 to DQ-9: veto policy, numeric values, calendar-restricted targets, API exposure, retention, durable store, replay across restarts and post-call checks, request selection, and evaluation controls.
- **Provider and privacy items:** U-7 to U-11 and U-14.
- **Other design items:**
  - U-12, the final-decision change specification;
  - U-13, the schema approval;
  - the market-state field paths (§6.2 [A]);
  - the eligible-candidate frequency (the no-call pilot, §21.7, which itself needs approval).
- **Roadmap and phases:** U-1 (roadmap placement) and the Phase 7 scope and acceptance are outside this document's authority.

**U-3 RESOLVED — OPTION (A) ADOPTED — DESIGN DOCUMENT UPDATED — NO IMPLEMENTATION AUTHORISED.**

---

## 23. Investigation: DQ-6 to DQ-9 (durable storage, replay, event selection, evaluation) (5 December 2026)

**Placement:** this follows §22 so that the existing section numbers stay unchanged.

*Decisions recorded afterwards in **§24** (design and plan inclusion only, with revised wording and conditions); this section is kept as the investigation record.* **Status (at the time of the investigation):** investigation and **recommendations only**. Nothing here is an accepted decision, and every recommendation is marked **[AP]**. U-3 is confirmed as **RESOLVED, Option (a)** (§22): only `APPROVED_FOR_MANUAL_REVIEW`, bound and consistent (`ACTIONABLE`) M15 candidates are ever assessed. Nothing in this section reopens it.

**Method:**
- read-only inspection of `journal_store.py`, `decision_cycle.py`, `application.py`, `adapters/economic_calendar.py`, `event_risk.py`, `replay/config.py` and `replay/simulation.py`;
- no database was opened, no production journal or `risk_assessment` record was read, and no provider was contacted.

### 23.1 DQ-6: durable SHADOW audit storage

#### 23.1.1 Verified facts [V]

| # | Question | Finding |
|---|---|---|
| 1 | Tables in production | v1-v6, registered in `MIGRATIONS` (`journal_store.py:847-854`): `meta`, `decision`, `risk_assessment`, `event`, `audit_log` (v1); `trade*`, `write_request` (v2); `decision_v3`, `shadow_scheduler_setting`, `evaluation_cycle`, `gate_outcome` (v3); `shadow_intent` (v4); `cost_policy_*`, `broker_observation`, `reconciliation_*`, `notification*` (v5); `trade_broker_link`, `reconciliation_discrepancy`, `evidence_*` (v6). The backend opens it as `JournalStore(data_dir)` with the default `MIGRATIONS` (`application.py:125`) |
| 2 | Staged or temporary only | v7 decision-cycle tables (`opportunity_cycle`, `opportunity_cycle_observation`, `opportunity_record`, `exposure_assessment`, `calendar_restriction`, `final_decision`, `decision_transition`; `journal_store.py:864-972`), available only as `MIGRATIONS_V7` (`:973`). The proposed v8 exists only in this document |
| — | **Dependency chain** | Versions are a single `PRAGMA user_version`. `_apply_migration` refuses any step other than `current + 1` (`migration_order`, `journal_store.py:1373-1376`). `_open_existing` refuses a database whose version exceeds the code's latest (`schema_unsupported`, `:1332-1334`). So `MIGRATIONS_V8 = MIGRATIONS_V7 + (8, …)` **cannot be applied to a v6 journal without first applying v7**, and the production backend (latest = 6) **would refuse to open** a v8 file. **The v8 proposal is unusable in production while v7 is absent.** |
| 3 | A context table independent of v7 | Not inside the production journal without a production migration. As a registered v7 it would take the slot of the staged decision-cycle v7, so the staged schema and its tests (`MIGRATIONS[-1][0] == 6`) would have to be renumbered. As v8, it needs v7. Either way: a production migration and separate approval |
| 4-5 | Linking without a parent row | Foreign keys are enforced on every connection (`journal_store.py:1419`). The v7 parent may be absent (not installed) or missing (a journal error is reported, not raised: `decision_cycle.py:396-405`). Associations must therefore be **by value**: `cycle_id`, `cycle_input_id`, `opportunity_id`, `candidate_id`, `proposal_ref` (= `setup.setup_id`) |
| 6 | Append-only convention | `BEFORE UPDATE` and `BEFORE DELETE` triggers raising `ABORT`. Observation counters may only increase (v7 and v3-v6 patterns, for example `gate_outcome_no_update`, `evaluation_cycle` transition guards) |
| 7 | Duplicates | v7 pattern: a `UNIQUE` natural key plus an observation-counter row (`decision_cycle.py:201-212`) |
| 8 | Failure versus the authoritative decision | Journal errors are caught and reported in `result["journal"]`, never raised (`decision_cycle.py:396-405`). Writes are serialised by one `_write_lock` per store |
| — | Store identity | `DB_NAME = "trading_journal.sqlite3"` and `KEY_NAME` are fixed constants (`journal_store.py:61-62`), so a second `JournalStore` needs its **own directory**. Migrating an existing store requires a verified key and a validated pre-migration backup (`:1345-1347`) |

#### 23.1.2 Designs compared [P]

| Criterion | **A. Standalone context tables in the production journal** | **B. Extension dependent on the decision-cycle journal (staged v8 on v7)** | **C. Separate research/audit database** |
|---|---|---|---|
| Compatible with current production schema | No: needs a production migration and renumbering of staged v7 | No: needs v7 **and** v8 registered (two production migrations) | **Yes**: the production journal is untouched |
| Durability | High (WAL, backup, audit chain) | High | High (SQLite); backups need their own procedure |
| Replay and idempotency | Key lookup across restarts | Same, plus joins to v7 rows | Key lookup across restarts |
| Failure isolation | Shares the file, write lock and refusal state with the trading journal | As A, and is coupled to the v7 write | **Separate file, lock and state**: a failure cannot affect the trading journal or the decision |
| Auditability | HMAC audit chain available | Same; strongest linkage to decisions | Own append-only tables; the audit chain only if the `JournalStore` machinery is reused |
| Migration complexity | High (production backup, key, approval) | Highest | Low: creates a new file (still a runtime artefact needing approval) |
| Risk of losing observations | Low | Low, but nothing is recorded while v7 is absent | Low, provided writes are two-phase (§23.1.3) |
| Operational complexity | Low (one file) | Low (one file) | Medium: a second file, retention, backup; misconfiguration risk if it is pointed at the wrong directory |
| Decision context available | Must still duplicate it (v7 is absent) | Joins to v7 | Must duplicate a minimal decision snapshot |

#### 23.1.3 Recommendation [P] [AP]

**Recommendation: Design C, a separate research/audit database** in its own directory (for example `data/context_research/`), managed by a **dedicated small store with its own database file name and its own migration chain**. The chain starts at its own v1 and carries a purpose marker in a meta table, which is checked on open, so it can never be mistaken for, or migrated as, the trading journal. Reusing `JournalStore` with a non-standard chain is **not** recommended. Its fixed file name and its version semantics would make a misdirected `data_dir` silently apply production migrations to the research file.
- **No production journal migration** is required. Creating the research database on the production machine is still a runtime action that needs your approval at stage 8.
- **Tables** (all append-only unless stated):
  - `context_store_meta`: purpose, schema version, created;
  - `context_attempt`: written **before** the provider call. Contains `attempt_id`, `assessment_key`, `attempt_no`, mode, `requested_utc`, `model_id`, `prompt_version`, `request_fingerprint`, `request_content` and the deadline. `UNIQUE(assessment_key, attempt_no)`;
  - `context_attempt_outcome`: one row per attempt (`UNIQUE(attempt_id)`), with the outcome (the four model outcomes or `UNAVAILABLE`), `failure_code`, the validated response fields, `received_utc`, latency, the returned model version (if provided [UPV]) and usage metadata (if provided [UPV]). A **partial unique index** on `assessment_key WHERE validation_status = 'valid'` allows at most one valid assessment per key. Partial indexes are a standard SQLite feature, to be confirmed against the bundled SQLite version at stage 6 [A];
  - `context_decision_snapshot`: `UNIQUE(cycle_id, opportunity_id)`. A minimal by-value copy of the authoritative context: identifiers, symbol, strategy, direction, `as_of_utc`, `valid_until_utc`, RE status, classification, the opportunity and cycle final states, presented ids, calendar restriction codes, and `evaluation_levels` (entry, SL, TP; **local only, never sent**);
  - `context_eligibility_observation`: per cycle and member, the eligibility funnel (§23.4.3) with **no** provider involvement;
  - `context_assessment_observation`: a mutable counter that may only increase (repeat observations);
  - `context_outcome_label`: written later by an explicitly run, offline labelling step (§23.4).
- **Incomplete and failed records:** an attempt with no outcome row is `INCOMPLETE` (a crash or a persistence failure after the call). `UNAVAILABLE` carries a failure code. Neither is ever deleted.
- **Failure handling:**
  - SHADOW writes happen after the authoritative result (§4.3); every store error is caught and reported as `context_shadow.persistence = "failed"`. *(Superseded by §25 DQ-4: reported through the safe diagnostic and internal status only, not in a response key.)*
  - **If the store is unavailable, SHADOW makes no provider call** (fail closed: without a durable attempt record there is no audit trail, no deduplication across restarts and no daily-cap rebuild).
- **Supports DQ-9:** every request content, model and prompt identity, outcome, decision snapshot, eligibility count and outcome label is durable and joinable by value.
- **Consequence for earlier text:**
  - §13.1 to §13.5 (staged v8) and §16 stage 6 describe Design B. If Design C is approved, they are superseded, and stage 6 becomes "research-store prototype on temporary directories".
  - **§13.0 option (i)** is Design C in outline.

### 23.2 DQ-7: replay, idempotency and post-call checks

#### 23.2.1 Verified facts [V] and provider unknowns [UPV]

- **Repeat submission:** the same members can be submitted any number of times. Every request re-runs the analyses, the RE, the exposure sample and the calendar snapshot. The replay check comes afterwards, and replays only when `outcome_cycle_id` is identical (`decision_cycle.py:471-494`).
- **`cycle_input_id`:** covers members, `as_of_utc`, `snapshot_id` and completeness, and **does not change with calendar data** (`opportunities.py:171-186`). It **does** change when a different set of members is submitted, even if one member's candidate is identical.
- **`opportunity_id`:** = strategy `candidate_id`, or the deterministic `"opp-"` fallback (`opportunities.py:341-342, 364`). It is stable for the same candle and setup. `proposal_ref` = `setup.setup_id`.
- **Current assessment key (§13.3):** includes `cycle_input_id`, `opportunity_id`, `request_fingerprint`, `model_id`, `prompt_version` and mode, so it distinguishes model, prompt, mode and request content.
- **Not-modified refreshes:** a refresh that returns "not modified" **re-stamps `retrieved_at_utc` on an unchanged snapshot** (`adapters/economic_calendar.py:423-440`). A fingerprint that includes `retrieved_at_utc` (as §6.2 proposed) would therefore change **without any change of content**. This is corrected in §23.3.
- **Model aliases [UPV]:** whether `gemini-3.5-flash-lite` is a pinned revision or an alias that may be re-routed, and whether responses report a model version, is **not verified** (U-9). A configured id alone therefore cannot prove the model revision.
- **Restart:** the cache and `self._results` are in memory only (§4.3). After a restart, an earlier assessment is retrievable **only** from a durable store (DQ-6).

#### 23.2.2 Proposed idempotency contract [P] [AP]

| # | Element | Proposal |
|---|---|---|
| 1 | Stable candidate identity | `opportunity_id` + `proposal_ref` + `as_of_utc` (candle). **Replaces `cycle_input_id` in the key**, so that adding another member to a cycle does not trigger a new call for an unchanged candidate. `cycle_input_id` and `cycle_id` are recorded as columns |
| 2 | Request fingerprint | SHA-256 of the canonical, application-controlled payload (§23.3.3: sorted keys, compact separators, UTF-8). It **excludes** request time, attempt counters, ages and `retrieved_at_utc` |
| 3 | Model identity | The configured `model_id` must be on an allow-list of pinned ids (aliases are refused, once U-9 shows how to tell them apart [UPV]). The returned model version (if provided) is recorded per outcome; a change starts a new evaluation segment. It cannot be part of the key, because it is known only after the call |
| 4 | Prompt and schema version | `prompt_version`, `request_schema_version` and `response_schema_version` are all in the key |
| 5 | Mode | In the key; shadow and enforce never share records |
| 6 | Calendar snapshot identity | `calendar_content_id` = SHA-256 of the selected event list (§23.3) plus the calendar status and coverage flag. It is part of the fingerprint. `retrieved_at_utc` is recorded but not hashed |
| 7 | Assessment timestamp | `requested_utc` and `received_utc` per attempt (recorded, not hashed) |
| 8 | Assessment expiry | A valid assessment may be reused only while `now < valid_until_utc − margin` (§10). **Expired, invalid, `UNAVAILABLE` and `INCOMPLETE` records are never reused** |
| 9 | Retry identity | `(assessment_key, attempt_no)`. Transient failures (timeout, 5xx, 429) may be retried in a later cycle, as a new attempt number. Content failures (invalid or inconsistent responses) are limited to a small per-key attempt cap **[AP, DQ-2]**. All attempts count against the usage caps |
| 10 | Replay across restarts | Before any call: look up the key in the cache, then in the durable store (`context_attempt_outcome`, valid and unexpired). If found, reuse it (the observation count increases) and make no call. If the store is unavailable, make no call (SHADOW) or return `UNAVAILABLE` → `WAIT` (ENFORCE) |

**Guarantees, stated separately:**

| Guarantee | Mechanism | Strength |
|---|---|---|
| G1: no duplicate provider calls | Cache, plus a durable attempt lookup before calling, plus an attempt row written before the call | **At most one call per (key, attempt number)**. A crash between the call and the outcome write leaves an `INCOMPLETE` attempt. A later attempt is a **new, counted** call. Exactly-once is **not** achievable |
| G2: no duplicate journal records | `UNIQUE(assessment_key, attempt_no)`; `UNIQUE(attempt_id)` on outcomes; a partial unique index on valid outcomes per key; observation counters for repeats | Enforced by the database |
| G3: retrieve an existing valid assessment | Key lookup (cache, then store), with an expiry check | Holds across restarts only with the store |
| G4: no reuse when substantive inputs change | Any change of candidate, selected events, calendar status, prompt, schema, model or mode changes the key | By construction. **Never** reuse across a changed key |

#### 23.2.3 Behaviour by scenario [P]

| Scenario | ENFORCE (before resolution) | SHADOW (after resolution and recording) |
|---|---|---|
| Provider timeout | `UNAVAILABLE` (`CONTEXT_TIMEOUT`) → `WAIT`; attempt and outcome recorded | Recorded; no effect |
| Response after proposal expiry | Discarded (`CONTEXT_LATE`) → `WAIT`. The resolver's fresh-clock expiry check also gives `PROPOSAL_EXPIRED` → `REJECT` | Recorded as `CONTEXT_LATE`; no effect |
| Crash before the assessment is persisted | No decision was returned. On the next request everything is re-evaluated; the `INCOMPLETE` attempt is visible; a new call is a new attempt (counted) | As ENFORCE; the authoritative decision had already been recorded where a journal exists |
| Provider succeeds but persistence fails | **Not used**: `UNAVAILABLE` (`CONTEXT_PERSISTENCE_FAILED`) → `WAIT`. An ENFORCE restriction or allowance must be auditable before it is used **[AP]** | *(Superseded by §25 DQ-4: not returned in any response; safe diagnostic only.)* Returned in `context_shadow` with `persistence: failed`; excluded from evaluation (not durable) |
| Same cycle replayed after a restart | Store lookup finds the valid, unexpired assessment, so there is no call and the same outcome, hence the same `outcome_cycle_id`. Without the store: `UNAVAILABLE` → `WAIT` (no call) | Store lookup reuses it, with the observation count +1; without the store, no call |
| Calendar snapshot changes | If the selected-event content or status changes: a new key and a new call (subject to caps). A re-stamp only (not modified): same key | Same |
| Model alias re-pointed | Not detectable from the configured id [UPV]. The returned version, if provided, shows the change; a mismatch with the segment baseline is recorded, and stage 9 must define whether ENFORCE stops on it **[AP]** | Recorded; a new evaluation segment |
| Original assessment malformed or stale | Never reused; a new attempt if the caps and attempt cap allow; otherwise `UNAVAILABLE` → `WAIT` | Same; recorded |

**Post-call checks [P]:**
- **ENFORCE, repeated after the call:**
  - response timeliness (`received < valid_until − margin`);
  - proposal expiry (the resolver with a fresh clock: `final_decision.py:127, 163`; authoritative);
  - **recommended [AP]:** re-evaluation of calendar freshness (`snapshot_view` freshness at the post-call instant) and exposure age, as **additional lower-only restrictions**. This resolves the DQ-7 question in §4.2 in favour of re-evaluation rather than accepting bounded staleness.
- **Authoritative and unchanged:** RE status and classification, the deterministic calendar windows (which already cover `[instant, valid_until]`), exposure trust, conflicts and the review guard.
- **SHADOW:** the post-call checks only **label** the record (late, stale); nothing is re-evaluated authoritatively.

### 23.3 DQ-8: verified calendar fields and the event-selection policy

#### 23.3.1 Verified calendar facts [V]

| Topic | Finding |
|---|---|
| Full snapshot fields | `CalendarSnapshot`: `week_start`, `retrieved_at_utc`, `source`, `events`, `freshness` (`fresh` or `stale`), `etag`, `last_modified` (`adapters/economic_calendar.py:55-63`). `CalendarEvent`: `event_name`, `currency`, `scheduled_at_utc`, `impact`, `actual`, `forecast`, `previous`, `source`, `retrieved_at_utc`, `freshness`, `source_event_id` (`:38-51`) |
| Summary-view fields | `event_name`, `currency`, `impact_label`, `impact` (mapped), `scheduled_at_utc` only (`event_risk.py:140-149`) |
| Timestamps of `actual`, `forecast`, `previous` | **None per value.** Only the snapshot's `retrieved_at_utc`, which is **re-stamped** on a not-modified refresh (`:423-440`). With the 6 h minimum fetch interval and 6 h maximum age (`event_risk.py` `SOURCE_DESCRIPTION`), a released `actual` can appear **up to about 6 h late**. A null `actual` for a past event means "not in the snapshot as of retrieval", not "not released" |
| Currency and impact | Free strings from the provider: currency upper-cased (`:274`). Validation is applied downstream: `relevance()` against `PROVIDER_CURRENCIES` plus `ALL` (unknown → `unclassified`); `map_impact()` exact `High`, `Medium`, `Low` (else `unknown`, fail closed) (`event_risk.py:67-88`) |
| Event ids | `source_event_id` from the provider row `id`, if present (`:207`). Whether the Forex Factory export supplies it is **not verified [UPV]** |
| Duplicates | `deduplicate_events`: identity = `source` + `source_event_id` when present; otherwise `source`, normalised name, currency and scheduled time. Chronological order (`:290-318`) |
| Stale and incomplete data | Snapshot `freshness`. `snapshot_view` derives status and code (unavailable, stale, malformed, coverage incomplete) and the provider-week coverage (`event_risk.py:91-163`) |
| Point-in-time history | **None.** `WeeklySnapshotCache` keeps **one file per week, atomically replaced** on each write (`:327-356`). Values available at assessment time survive **only** if the request content is stored (Design C stores it) |

#### 23.3.2 Deterministic event-selection policy [P] [AP]

1. **Source:** the cycle's `CalendarSnapshot` events (already de-duplicated by the adapter).
2. **Currency matching:** `relevance(currency, pair_legs(symbol))`. `applies` (a leg or `ALL`) → include. `unclassified` (missing or unknown currency) → **include, flagged**, consistent with the deterministic filter's fail-closed treatment. `not_applicable` → exclude.
3. **Impact filtering:** `map_impact`: `high`, `medium` and `unknown` → include; `low` → exclude (as in the deterministic filter).
4. **Time window:** `scheduled_at_utc` in `[as_of_utc − 12 h, as_of_utc + 12 h]`, inclusive. Events with **no scheduled time** that pass rules 2 and 3 → include, flagged `time_unknown`. The window is proposed and needs approval.
5. **Coverage:** if the window is not inside the snapshot's provider-week coverage, set `coverage_complete: false`. ENFORCE makes no call in this case (the calendar is not usable). SHADOW records it, and evaluation stratifies by it.
6. **Ordering:** time-unknown events last; then `scheduled_at_utc`; impact rank (`high`, `unknown`, `medium`); currency; normalised name; `event_ref`.
7. **Duplicate handling:** the adapter de-duplicates. The selection also drops a repeated `event_ref` (defensive), and counts it.
8. **`event_ref`:** a deterministic hash of the adapter's identity (`source` + `source_event_id`, else source, normalised name, currency and time).
9. **Missing fields:** the name is guaranteed by the adapter. A missing currency or impact is handled by rules 2 and 3. A null `actual`, `forecast` or `previous` is sent as null, with the request stating "value as of `retrieved_at_utc`; null means not present in the snapshot". Nothing is inferred.
10. **Maximum count and truncation:** at most **20** events. **No truncation [P]:** if more than 20 events qualify, there is **no call**, and the result is `UNAVAILABLE` (`CONTEXT_INPUT_TOO_LARGE`). This supersedes the §6.2 "cap by proximity, send `events_omitted`" proposal, because any truncation changes the information assessed. How often this happens must be measured in the no-call pilot (the would-be count is recorded).
11. **Sanitising:** control characters are stripped; the name is capped at 120 characters and values at 32 characters. Capping is applied **before** fingerprinting, and every capped field is flagged, so capping is visible, never silent.
12. **Never included:** headlines (U-5); account information, credentials, personal data, size, entry, SL and TP (§6.1).

#### 23.3.3 Request-size measurement [P] [AP]

| Candidate measure | Measurable before sending? | Assessment |
|---|---|---|
| Serialised JSON character count | Yes | Not recommended: characters are not bytes |
| **UTF-8 bytes of the canonical application payload** (sorted keys, `(",", ":")` separators, `ensure_ascii=False`) | **Yes, deterministic** | **Recommended primary limit**: provider-independent, and equal to what is fingerprinted |
| Complete HTTP request body (payload + prompt template + response schema + provider envelope) | Yes, once the body is built (headers excluded) | **Recommended secondary limit**: catches growth in the prompt or schema |
| Complete wire request, including headers | Partly (the transport adds headers) | Not used |
| Provider token count | **No**, not without an extra provider call (a token-count endpoint is [UPV]) | Not used for gating; usage metadata, if returned, is recorded after the call |

**Proposed limits [AP]:**
- application payload ≤ 12 KB (12,288 UTF-8 bytes): 20 events at the caps above plus the fixed fields fit with margin;
- full body ≤ a value fixed at stage 2, once the prompt and schema sizes and the provider limits are known (U-9).

**Exceeding either limit:** no call; `UNAVAILABLE` (`CONTEXT_INPUT_TOO_LARGE`); recorded with the measured sizes. The content is never altered to make it fit.

### 23.4 DQ-9: prospective evaluation protocol [P] [AP]

#### 23.4.1 Protocol elements

| # | Element | Proposal |
|---|---|---|
| 1 | Primary research question | Among approved M15 candidates (U-3 (a)), is a Gemini restriction (`DELAY` or `VETO`) associated with a lower target-first rate than `ALLOW_REVIEW`, **beyond** what the calendar-only baseline explains? |
| 2 | Primary outcome | Binary `TARGET_FIRST` vs `STOP_FIRST` among resolved candidates (gross, price-only) |
| 3 | Fixed outcome horizon | **H M15 bars, pre-registered.** No value is proposed without a basis. Recommended basis: the approved M15 holding period (`COST_TERMS` holding `max_hours`), which does not exist until Phase 7 provides verified terms. Until then, H is **unresolved**. Candidates still open at H are `UNRESOLVED` (censored) |
| 4 | Entry assumption | Reuse the existing replay convention [V: `replay/simulation.py:1-24`, `replay/config.py:118-122`]: fill at the **open of the candle after the decision candle** (BUY at ask = open + spread, SELL at the bid). Sensitivity: the proposal's `entry_price` at `evaluated_at_utc` |
| 5 | Stop and target definition | The proposal's SL and TP (from `evaluation_levels`). Exits trigger on the closing side (BUY on bid bars; SELL on ask = bid + spread), as in replay [V]. The spread source (recorded at evaluation, or assumed) is labelled |
| 6 | Same-candle tie | `conservative_stop_first` with the `ambiguous_intrabar` flag [V: the replay convention]. Sensitivity: exclude ambiguous candidates |
| 7 | Gap-through | Through the stop at an open: stop outcome (exit at the open). Through the target: target outcome (exit at the target, no favourable fill) [V: the replay convention]. Flagged |
| 8 | Data-quality exclusions | Missing, unclosed or gap-flagged bars inside the horizon (existing T1/T3/T4 data-quality evidence) → `OUTCOME_UNAVAILABLE`, reported per reason; never silently dropped |
| 9 | Candidate deduplication | One per `opportunity_id` + `proposal_ref` (the first valid assessment); repeats feed the consistency measure only |
| 10 | Repeated-setup clustering | Same symbol, strategy and direction, with SL and TP within a pre-registered tolerance (in points), on candles within the horizon of the first. Primary analysis: one per cluster (the earliest); sensitivity: all candidates with cluster-robust intervals |
| 11 | Minimum observation period | **Not fixed without a basis.** It must cover a pre-registered set of sessions and symbols, and ends at the earlier of reaching the minimum count or a pre-registered maximum date. No early stopping on results |
| 12 | Minimum candidate count | Derived from a power calculation, pre-registered. **Illustration only, not a proposal:** detecting a 15-point difference (35 % vs 20 % target-first) at α = 0.05 and 80 % power needs about 135 clusters **per group** (n ≈ (1.96 + 0.84)² × [0.35·0.65 + 0.20·0.80] / 0.15² ≈ 135). With an unknown restriction rate r, total clusters ≈ 135 / r (for example, about 675 at r = 0.2). The rate r, the base rate and the achievable cadence are **unknown** (§23.4.3) |
| 13 | Interval method | Newcombe hybrid score interval (Wilson-based) for the difference in proportions; a cluster bootstrap as sensitivity |
| 14 | Calendar-only baseline | The same comparison with groups set by the deterministic filter's restriction status, and separately by "relevant high/medium event within ±2 h". Gemini's separation is tested **within** calendar strata (Mantel-Haenszel). Incremental value requires separation beyond the baseline |
| 15 | Permutation baseline | Gemini labels permuted at **cluster** level within strata (symbol × calendar density), preserving the observed restriction rate; at least 10,000 permutations; one-sided p-value for the observed difference |
| 16 | Stratification | Strategy, symbol, session, calendar density and coverage completeness. Subgroup claims are only pre-registered ones |
| 17 | Missing outcomes | `OUTCOME_UNAVAILABLE` and `UNRESOLVED` are excluded from the primary analysis and reported. Sensitivity: all as stop-first, and all as target-first |
| 18 | Model and prompt tracking | `model_id`, the returned version [UPV], `prompt_version` and the schema versions on every row. Each change starts a segment, and segments are never pooled without stating it |
| 19 | Availability and latency | Valid / attempted (overall and per failure code); `INCOMPLETE` count; p50 and p95 latency; from the attempt and outcome tables |
| 20 | Cost and usage | Calls per UTC day against the caps; tokens if returned [UPV]; zero billing as a precondition (U-7). The free-tier nominal cost is recorded as zero, but usage is still tracked |

**Groups reported:** `ALLOW_REVIEW`, `DELAY`, `VETO`, `INSUFFICIENT_DATA`, `UNAVAILABLE`, and **excluded before assessment** (from `context_eligibility_observation`, by reason). The primary comparison is `ALLOW_REVIEW` vs `DELAY ∪ VETO`. `INSUFFICIENT_DATA` and `UNAVAILABLE` are separate categories, with the sensitivity analysis of §14.

**Look-ahead controls:**
- the stored request content is the only model input;
- outcome bars are strictly after `evaluated_at_utc`;
- calendar values are those in the snapshot at request time, with the known lag of up to 6 h;
- no revised values, future events or headlines are used;
- labels are computed only after the horizon has closed.

#### 23.4.2 What results can and cannot show

| Level | Required evidence | Status |
|---|---|---|
| Descriptive association | The groups' target-first rates with intervals | Possible once N accrues |
| **Incremental filtering value** | Separation beyond the calendar-only baseline within strata, **and** beyond the permutation baseline, at cluster level | The most this protocol can support |
| Predictive performance | Replication in a **second, independent, pre-registered** prospective period, with a frozen model, prompt and segment | Not supported by a single period |
| Net trading performance | Verified costs, executable fills, sizing | **Not claimable**: costs are unverified (Phase 7), execution is disabled |

**Gemini chooses the groups.** A difference may reflect what the model keys on (calendar density, session, strategy). Both baselines address this only partly:
- the **calendar-only baseline** controls for the information that the deterministic filter also sees, but not for other correlates (session, volatility);
- the **permutation baseline** tests against random labels, not against a competent simple rule.

Neither establishes causation. Both are necessary; together they are still not sufficient for a claim of predictive skill.

#### 23.4.3 Feasibility and eligibility frequency

- **Known [V]:** with empty `COST_TERMS`, no candidate is approved, so **the eligible count is zero** and no evaluation can begin before Phase 7 (§22.2).
- **Unknown:** the restriction rate, the base target-first rate and the achievable cadence of manual cycles.
- **Measurable now, without Gemini (a no-call pilot, which itself needs approval):**
  - the per-cycle funnel: complete M15 members → coordinator-preferred → reaching the RE → full proposal → approved → would-be event count and payload size;
  - the costs-not-established pattern, counted **only** as an **upper bound** on future approvals (masking, §21.3). It is never used for eligibility.

  These counts go to `context_eligibility_observation` in the Design C store.
- **If the achievable N cannot reach the pre-registered precision** within the maximum period, the evaluation is restricted, in advance, to descriptive and operational results (availability, latency, consistency, agreement with the calendar). No filtering-value claim is made.

### 23.5 Cross-decision dependencies

| Decision | Depends on | Why |
|---|---|---|
| DQ-7 restart replay, G1 and G3 | **DQ-6** | Restart-safe lookup and the attempt record need the durable store |
| DQ-7 request fingerprint and calendar identity | **DQ-8** | The key hashes the selected-event content and the payload canonicalisation |
| DQ-8 limits (full body, tokens) | **U-9 (stage 2)** | Provider limits and prompt and schema sizes are not yet known [UPV] |
| DQ-7 model identity | **U-9** | Alias versus pinned id, and whether a returned version exists [UPV] |
| DQ-9 validity | **DQ-8** | Coverage flags, the `actual` lag and the no-truncation rule define which candidates are comparable |
| DQ-9 data | **DQ-6** | Durable request, model, prompt, outcome, snapshot, eligibility and label records |
| DQ-9 horizon (H) | **Phase 7** | The basis is the approved M15 holding period |
| DQ-9 start | **Phase 7 acceptance, then U-3 reassessment** | Zero eligible candidates until then |
| Stage 8 (live SHADOW) | DQ-6 to DQ-9, U-7 to U-11, U-14, Phase 7 | §22.2 |
| Production journal migration | Not required by the recommended Design C | Required only if A or B were chosen (separate approval) |
| DQ-2 (numeric values) | DQ-7 attempt cap, DQ-8 limits | The values are set together |

### 23.6 Recommended implementation order (not started; each step needs its own approval)

1. **Decisions on this section:**
   - DQ-6 (Design C);
   - DQ-7 (the idempotency contract, ENFORCE persistence-before-use, post-call re-evaluation);
   - DQ-8 (the selection policy, no truncation, the size measures);
   - DQ-9 (the protocol skeleton).
2. **Stage 2, provider verification (U-8, U-9):** model aliases and versions, token and body limits, usage metadata. No API call.
3. **Stage 4, pre-registration:** DQ-9 values that do not depend on Phase 7 (clustering tolerance, intervals, permutations, strata).
4. **Stage 5, final-decision change specification (U-12):** including the ENFORCE persistence-before-use rule and post-call restrictions.
5. **Stage 6 (revised): research-store prototype (Design C)** on temporary directories only, with tests (append-only, partial unique index, attempt and outcome two-phase writes, purpose-marker refusal).
6. **Stage 7, shadow implementation with a fake transport**, including the eligibility funnel and the selection policy.
7. **No-call pilot** (separate approval: the research store on the production machine, no provider) to measure the funnel and the would-be request sizes.
8. **Phase 7 acceptance**, then the U-3 eligibility reassessment, then fixing H and the minimum N.
9. **Stage 3 (U-10 privacy), U-7 and U-14**, then **stage 8, live SHADOW**.
10. **Stage 9, ENFORCE:** a separate decision.

### 23.7 Remaining unresolved decisions

- The DQ-6 to DQ-9 recommendations above, all **[AP]**.
- DQ-1 to DQ-5.
- U-7 to U-12, U-13 (superseded in form if Design C is chosen) and U-14.
- U-1.
- [UPV] items: model aliases and versions, token limits, usage metadata, the presence of `source_event_id` in the export.
- The DQ-9 horizon H and minimum N (they wait for Phase 7 and the pilot).
- The market-state field paths (§6.2 [A]).

### 23.8 Explicit approvals required

*Original investigation wording, kept for history. The decisions as approved, with revised wording, are in §24.1; item 8 is recorded there as an exclusion, not an approval.*

1. Design C as the durable store (DQ-6), and later the creation of the research database on the production machine (stage 8 or the pilot).
2. The idempotency contract, including replacing `cycle_input_id` in the key with candidate identity, and excluding `retrieved_at_utc` from the fingerprint (DQ-7).
3. ENFORCE persistence-before-use and post-call re-evaluation of freshness and exposure age (DQ-7; applied at stage 9).
4. The event-selection policy: the ±12 h window, the 20-event maximum, no truncation, and the field caps (DQ-8).
5. The size measures and the 12 KB payload limit; the full-body limit after stage 2 (DQ-8, DQ-2).
6. The DQ-9 protocol skeleton; the H and N basis; the clustering tolerance.
7. The no-call pilot as an implementation stage.
8. Any production journal migration (**not** recommended or requested here).

### 23.9 Decision register update (recommendations, not decisions)

*Superseded by §24.1 and the §17 register.*

| ID | Status after this investigation | Recommendation | Blocks |
|---|---|---|---|
| DQ-6 | Investigated; **awaiting approval** | Design C: a separate research store with its own file and chain, by-value links, two-phase attempt and outcome writes, no call without the store | 6, 7, 8 |
| DQ-7 | Investigated; **awaiting approval** | §23.2.2 contract and guarantees G1-G4; ENFORCE persistence-before-use; post-call re-evaluation | 5, 7, 9 |
| DQ-8 | Investigated; **awaiting approval** | §23.3.2 policy; no truncation (`CONTEXT_INPUT_TOO_LARGE`); the UTF-8 payload limit plus a full-body limit; content-hash calendar identity | 7 |
| DQ-9 | Investigated; **partially specified, awaiting approval**; H and N blocked by Phase 7 and the pilot | §23.4 protocol; claims limited to incremental filtering value at most; no net-performance claims | 8 |

**DQ-6 TO DQ-9 INVESTIGATION COMPLETE — AWAITING USER REVIEW AND DECISIONS — NO IMPLEMENTATION AUTHORISED.**

---

## 24. Decision record: DQ-6 to DQ-9 (5 December 2026)

**Authority:** your explicit approval of the eight decisions reviewed in the ChatGPT project conversation on 5 December 2026, using the revised wording and conditions recorded below. The §23.8 list is kept unchanged as the investigation's original wording. **Where §23 and this section differ, this section governs.**

**Scope of these approvals:** **design decisions and plan inclusion only.** They authorise **no** implementation, no database creation, no migration, no provider call, no credential, no configuration or runtime change, no roadmap change and no implementation stage (including Phase 7). **U-3 is unchanged** (§22): only RE `APPROVED_FOR_MANUAL_REVIEW` candidates, bound and consistent (`ACTIONABLE`) on M15, are ever assessed; `UNVERIFIED` and `REJECTED` remain excluded.

**Status categories used below:**
- **APPROVED (design):** an approved design principle;
- **PROVISIONAL:** an approved parameter whose value may change once its dependency is met;
- **DEFERRED:** not decided;
- **SEPARATE AUTHORISATION:** an implementation or runtime step that needs its own explicit approval.

### 24.1 The eight decisions

| # | Decision | Status | Recorded terms |
|---|---|---|---|
| 1 | **DQ-6: Design C** | **APPROVED (design)** | §23.1.3 is the durable SHADOW audit-storage design: a **dedicated research store** with its own directory, file name, migration chain and a purpose marker checked on open; by-value links (no foreign keys to journal tables); two-phase attempt and outcome writes; **no provider call when the store is unavailable**. **Design C supersedes the staged v8 design** (§13.1-§13.5, §16 stage 6 as originally written). **No database is created.** Creating the research database anywhere, including on the production machine: **SEPARATE AUTHORISATION** |
| 2 | **DQ-7: idempotency** | **APPROVED (design)**, with provisional elements | The §23.2.2 contract and guarantees **G1-G4**. Candidate identity (`opportunity_id`, `proposal_ref`, `as_of_utc`) replaces `cycle_input_id` in the key (`cycle_input_id` and `cycle_id` are kept as recorded columns). `retrieved_at_utc` is **recorded for provenance** but excluded from the fingerprint. **Exactly-once provider execution is not claimed.** **PROVISIONAL:** model identity (element 3), pending U-9; the attempt cap, pending DQ-2 |
| 3 | **ENFORCE persistence-before-use** | **APPROVED** as a binding requirement for the future stage 5 specification | An ENFORCE assessment must be **durably stored before it can influence a decision**. On persistence failure: `UNAVAILABLE` with `CONTEXT_PERSISTENCE_FAILED` → `WAIT` (fail closed). **DEFERRED:** post-call re-evaluation of calendar freshness and exposure age, to the stage 5 review. ENFORCE itself remains unauthorised (stage 9) |
| 4 | **DQ-8: event selection** | **APPROVED (design)**, with provisional values | The §23.3.2 policy, including **fail-closed inclusion** of unclassified currencies, unknown-impact events and events with unknown scheduled times. **Preserve the exact calendar data supplied to each assessment** (the selected events as sent, in `request_content`). Record provenance fields **when available**: source, `week_start`, `retrieved_at_utc`, freshness, `etag`, `last_modified`, calendar status and code, coverage, and a content hash. **Fields that are unavailable are explicitly marked unavailable, never invented.** Preserve the known value-timing limitations: no per-value timestamps; `actual` may lag up to about 6 h; a not-modified refresh re-stamps `retrieved_at_utc`. **Never substitute a later refresh for the original snapshot.** The deterministic calendar filter remains **authoritative** and cannot be overridden by Gemini. **PROVISIONAL:** the ±12 h window and the 20-event maximum, pending the no-call pilot |
| 5 | **DQ-8 / DQ-2: size measures** | **APPROVED (design)**, with provisional and deferred values | **Primary measure:** canonical UTF-8 payload bytes. **Secondary measure:** the full request body. **No provider call when a limit is exceeded** (`CONTEXT_INPUT_TOO_LARGE`). **PROVISIONAL:** the 12 KB (12,288-byte) payload limit (DQ-2). **DEFERRED:** the full-body limit, to stage 2 provider verification |
| 6 | **DQ-9: evaluation** | **APPROVED (design)**, with unresolved values | The §23.4.1 protocol skeleton and the §23.4.2 claim limits. **The initial evaluation may establish filtering value only; it must not claim predictive skill or profitability.** Basis of H: the Phase 7 approved M15 holding period. Basis of N: a pre-registered power calculation. **DEFERRED (unresolved):** the values of H and N, and the clustering tolerance, until their dependencies (Phase 7, the no-call pilot, a proposed tolerance) are met. Formal pre-registration remains U-11 (stage 4) |
| 7 | **No-call pilot** | **APPROVED for plan inclusion only** | Implementation and operation: **SEPARATE AUTHORISATION**, after DQ-6 and a review of the stage 6 prototype. The costs-not-established count is an **upper bound only, not an eligibility estimate** (§21.3) and is never used for eligibility. No provider call; no effect on decisions |
| 8 | **Production migration exclusion** | **RECORDED EXCLUSION** (not an approval) | **No production trading-journal migration and no production database creation is authorised by these decisions.** Any future production database creation or migration requires its own specific, explicit approval |

### 24.2 Consequential document updates (documentation only)

- **Header:** decision line.
- **§6.2:** fingerprint and truncation notes now point to the approved rules.
- **§10:** rows added for `CONTEXT_PERSISTENCE_FAILED` and the `INCOMPLETE` attempt state.
- **§13:** a superseded banner; §13.0 note; §13.3 note.
- **§16:** stage 6 redefined as the Design C research-store prototype; stage 8 preconditions.
- **§17:** U-13 and DQ-2, DQ-6, DQ-7, DQ-8 and DQ-9 rows.
- **§23:** status note, plus pointers at §23.8 and §23.9.

The earlier text is kept for history. Where it conflicts with this section, this section governs.

### 24.3 Remaining provisional, deferred and separately authorised items

- **PROVISIONAL:** DQ-7 model identity (U-9) and attempt cap (DQ-2); the DQ-8 ±12 h window and 20-event maximum (pilot); the 12 KB payload limit (DQ-2).
- **DEFERRED:** post-call freshness and exposure-age re-evaluation (stage 5); the full-body limit (stage 2); the DQ-9 H, N and clustering tolerance (Phase 7, pilot).
- **SEPARATE AUTHORISATION:** creating the research database (any location); implementing and operating the no-call pilot; every implementation stage (§16: 2-10); any production migration or production database creation; Phase 7.
- **Still open:** DQ-1 to DQ-5 (DQ-2 partly provisional). *Since decided in §25 (design only; some values provisional or deferred);* U-1, U-5, U-7 to U-12 and U-14; U-13 (now the Design C schema); the market-state field paths (§6.2 [A]); and the [UPV] provider facts.

**DQ-6 TO DQ-9 DECISIONS RECORDED — DESIGN AND PLAN INCLUSION ONLY — NO IMPLEMENTATION AUTHORISED.**

---

## 25. Decision record: DQ-1 to DQ-5 (5 December 2026)

**Authority:** your explicit approval of the five recommendations reviewed in the ChatGPT project conversation on 5 December 2026, including all conditions, provisional values, restrictions and deferred items recorded below. The evidence is in `docs/PHASE_6_GEMINI_DQ1_DQ5_INVESTIGATION.md`.

**Scope:** **design decisions only.** These approvals authorise no implementation, provider call, database creation, configuration or runtime change, and no SHADOW or ENFORCE activation. **Where earlier text in this document conflicts with this section, this section governs**; the earlier wording is marked superseded and kept for history.

**Preserved unchanged:**
- U-3 (§22): only RE `APPROVED_FOR_MANUAL_REVIEW` candidates, bound and consistent (`ACTIONABLE`) on M15, are eligible; `UNVERIFIED` and `REJECTED` remain excluded;
- the DQ-6 to DQ-9 decisions (§24), including Design C;
- the `CONTEXT_STORE_UNAVAILABLE` and `CONTEXT_PERSISTENCE_FAILED` safeguards;
- deterministic calendar authority;
- the production-migration and production-database exclusion (§24 item 8);
- Phase 7 as a separate workstream.

**Status categories:** as in §24 (APPROVED (design), PROVISIONAL, DEFERRED, SEPARATE AUTHORISATION).

### 25.1 DQ-1: veto and fallback policy: **APPROVED (design)**

§9.3 is approved unchanged, with these clarifications:
1. `VETO` produces `CONTEXT_VETO` (non-temporary), giving `REJECT` **for that opportunity only**.
2. **No** re-coordination, re-selection or second Risk Engine call within a member.
3. Cross-member presentation continues **only** through the existing resolver (`final_decision.py:277-298`).
4. Every other opportunity must independently pass all required checks, including **its own bound `ALLOW_REVIEW`**.
5. A `VETO` **cannot remove or resolve `UNRESOLVED_CONFLICT`**. Conflicts are linked from the `actionable` flags before any restriction (`opportunities.py:420-493`), so the opposite side keeps its `REJECT`.
6. Late, expired or stale assessments are **never reused** (consistent with §24 item 2).
7. SHADOW results remain **completely separate** from authoritative decisions.

ENFORCE remains **unauthorised** (stage 9).

### 25.2 DQ-2: numeric values and operational limits: **PROVISIONAL values and APPROVED rules; some values DEFERRED**

**PROVISIONAL design values:**

| Parameter | Provisional value |
|---|---|
| Provider per-attempt timeout | 10 s |
| Transient retries | 1 |
| Retry backoff | 0.5 s (before the single retry) |
| Proposal-expiry safety margin | 60 s |
| Per-target deadline | min(timeout × (retries + 1) + backoff, `valid_until` − now − margin), at most about 20.5 s |
| Attempts per assessment key per mode | at most 2 |
| Targets per cycle | at most 4 |
| Provider calls per cycle | at most 8 |
| In-memory cache | 64 entries |
| Request field limits | `candidate_ref` ≤ 128 chars; strategy reason codes ≤ 20 × 64 chars; cautions ≤ 10 × 200 chars; event name ≤ 120 chars; event values ≤ 32 chars |
| Response field limits | reason codes ≤ 5; cited refs ≤ 10; explanation display ≤ 600 chars |

**APPROVED rules:**
- **Per-cycle context budget (structural requirement):**
  - a target that cannot start within the remaining budget receives `CONTEXT_DEADLINE`;
  - in ENFORCE this is `UNAVAILABLE` and fails closed to `WAIT`;
  - in SHADOW it is recorded as a not-called or unsuccessful research outcome and cannot affect the authoritative decision;
  - **no new provider call may start after the cycle budget is exhausted.**
- **Usage caps:** daily and per-minute caps stay **strictly below verified provider quotas**, with a headroom fraction established at stage 2.
- **The in-memory cache provides no cross-restart idempotency and does not replace Design C.** Cross-restart retrieval and duplicate prevention rely on the Design C store (§24 items 1-2).

**DEFERRED:**
- circuit-breaker thresholds and recovery values (the §10 figures stay as unapproved proposals);
- daily and per-minute usage-cap values (U-8);
- the numeric per-cycle budget (stage 2);
- the full request-body limit (stage 2; already deferred in §24 item 5).

**Unchanged (§24):** the DQ-8 provisional values (12 KB payload, 20 events, ±12 h).

### 25.3 DQ-3: calendar-restricted candidates: **APPROVED (design)**

This supersedes the earlier DQ-3 proposal in §17.

| Mode | Rule |
|---|---|
| OFF | No Gemini assessment |
| ENFORCE | **No provider call** for a candidate already restricted by the deterministic calendar filter (any restriction in `o["calendar"]`). Recorded as `not_called` with reason `CALENDAR_RESTRICTED`. No Gemini restriction code is added, because the row is already `WAIT` by the calendar |
| SHADOW | May assess U-3-eligible calendar-restricted candidates when a calendar snapshot **exists and parses**, including appropriately labelled `stale` or `coverage_incomplete` snapshots. **Skip** unavailable or malformed snapshots and record the reason. The calendar-restricted status is recorded in the research assessment |

**In both modes:**
- calendar restrictions remain **authoritative**;
- Gemini can **never** override a calendar `WAIT`;
- no SHADOW research assessment can change a decision.

### 25.4 DQ-4: SHADOW result visibility: **APPROVED (design)**, with research-store-only scope

- Individual SHADOW assessments remain **only** in the Design C research store.
- **No `context_shadow`** in `POST` or `GET` responses. Individual shadow assessments are **never** stored in `self._results` or `self.last`.
- Aggregate operational status (mode, store state, calls today versus cap, circuit state) may be available through an **internal, read-only service interface**, subject to verified access controls. It is **not** exposed through a potentially externally accessible API until authentication and access controls are verified. (The server binds to `127.0.0.1` by default but can be overridden, `config.py:20, 97`; API authentication has not been verified.)
- **SEPARATE AUTHORISATION:** per-assessment API exposure, frontend display and an offline read-only report.
- Research information stays distinct from authoritative trading decisions.

### 25.5 DQ-5: retention: **APPROVED principles; durations DEFERRED**

1. One Design C file per evaluation segment, and one for the no-call pilot.
2. Retain all records in a segment **at least** until its evaluation report is completed and reviewed.
3. **Never** store raw provider response bodies, HTTP headers, credentials or account data.
4. Delete **whole files only**. Never selectively delete individual append-only records (the triggers forbid it by design).
5. Deletion requires **explicit approval** and a **dry-run review** first.
6. Backup copies are **included** in the deletion scope.
7. Research records are **never deleted automatically**.
8. Aggregate reports containing no request content may be retained indefinitely.
9. Deletion metadata is recorded **outside the deleted file**: the segment, the affected files and backups, the deletion date and the approval. It does not retain deleted assessment content. The recording mechanism is to be specified with the store (U-13).

**DEFERRED:** retention durations, until the DQ-9/U-11 evaluation period, H and N are established.

### 25.6 Consistency updates made (documentation only)

- **§4.2:** a step 0 skips calendar-restricted targets (DQ-3); the per-cycle budget is noted.
- **§4.3:** steps 2, 3 and 5 superseded by DQ-4; the placement note clarified (timing kept, output to the research store only).
- **§20 (R-5):** superseded note.
- **§5.1:** item 5 added (no calendar restriction).
- **§5.2:** calendar-restricted handling.
- **§8.1:** the "Result exposure" row.
- **§9.3:** heading status.
- **§10:** parameter table statuses; `CONTEXT_DEADLINE`, cycle-budget and calendar-restricted rows; the SHADOW cell of the persistence row aligned with DQ-4 (the store row already safe-diagnostic only); the stale-input row aligned with DQ-3.
- **§11.2:** usage tracking.
- **§13.4:** retention.
- **§15:** the frontend row and new test rows.
- **§16:** stage 7.
- **§17:** the DQ-1 to DQ-5 rows.
- **§19:** item 3.
- **§23:** notes on its response-based wording.
- **§24.3:** pointer.

### 25.7 Remaining provisional and deferred items after this record

- **PROVISIONAL:** the §25.2 table; the DQ-7 model identity and attempt-cap basis (§24); the DQ-8 window, event count and payload limit (§24).
- **DEFERRED:**
  - circuit-breaker values;
  - usage-cap values and headroom fraction (stage 2);
  - the per-cycle budget value (stage 2);
  - the full-body limit (stage 2);
  - post-call freshness and exposure re-evaluation (stage 5);
  - DQ-9 H, N and clustering tolerance;
  - DQ-5 durations.
- **SEPARATE AUTHORISATION:**
  - every implementation stage;
  - creating any research database;
  - the no-call pilot's implementation and operation;
  - per-assessment API or UI exposure and the offline report;
  - any production migration or production database creation;
  - Phase 7;
  - SHADOW or ENFORCE activation.

**DQ-1 TO DQ-5 DECISIONS RECORDED — DESIGN ONLY — NO IMPLEMENTATION AUTHORISED.**
