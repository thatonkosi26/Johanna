# R-Phase 4 and R-Phase 5 — Specification Addendum and Criterion Traceability

**Authoritative source:** *JOHANNA — Development Roadmap 2026–2027* (claude.ai artifact
`GLjht2JdmfoiPvhXJG9sg8`), served version `1796411024-39fa` (user-designated "version 25");
`index.html` SHA-256 `0effaeab6d92219480331ccaac9c21ff1853048052e336df9b323f9a64cee6b1`
(verified with the artifact file listing on 2026-12-04). The criteria below are copied verbatim
from that file's `SCHEDULE["4"]` and `SCHEDULE["5"]` arrays.

**Criterion IDs are derived.** The roadmap gives no native criterion identifiers. `R4-Dn-ACm` /
`R5-Dn-ACm` mean "R-Phase 4 (or 5), day/work item *n* in roadmap order, acceptance criterion *m*
in roadmap order". They are labels for traceability only.

**Precedence.** The roadmap and the user-approved decision register (DD-01 … DD-36, supplied with
the R-Phase 4/5 assignment) take precedence over the historical
`docs/P6_OPPORTUNITY_DETECTION_INVESTIGATION.md`, which is kept unchanged as historical context.

**Naming.** "RE" is the existing risk engine (`src/johanna/risk_engine.py`), which calls itself
"Phase 4". It is **not** roadmap R-Phase 4. Roadmap R-Phase 4/5 are the new downstream layers.

## 1. The 39 acceptance criteria (verbatim)

### R-Phase 4 — Opportunity detection and ranking

| ID | Work item (roadmap title) | Criterion (verbatim) |
|---|---|---|
| R4-D1-AC1 | Opportunity acceptance criteria | Criteria are measurable and deterministic |
| R4-D1-AC2 | Opportunity acceptance criteria | Per-strategy and combined criteria defined |
| R4-D1-AC3 | Opportunity acceptance criteria | Criteria checked against Phase 3 outputs |
| R4-D2-AC1 | Deterministic ranking | Same inputs always give the same ranking |
| R4-D2-AC2 | Deterministic ranking | Ties broken by a documented rule, not strategy priority |
| R4-D2-AC3 | Deterministic ranking | Tests pass |
| R4-D3-AC1 | Duplicate and overlap detection | Duplicates from different strategies detected |
| R4-D3-AC2 | Duplicate and overlap detection | Overlaps kept and linked, not deleted |
| R4-D3-AC3 | Duplicate and overlap detection | Tests pass |
| R4-D4-AC1 | Exposure-aware prioritisation | Existing exposure lowers priority of correlated opportunities |
| R4-D4-AC2 | Exposure-aware prioritisation | Reasoning shown in the output |
| R4-D4-AC3 | Exposure-aware prioritisation | Tests pass |
| R4-D5-AC1 | Phase 4 acceptance | Ranking is identical across reruns |
| R4-D5-AC2 | Phase 4 acceptance | Duplicate handling verified |
| R4-D5-AC3 | Phase 4 acceptance | All Phase 4 tests pass |

### R-Phase 5 — Decision intelligence

| ID | Work item (roadmap title) | Criterion (verbatim) |
|---|---|---|
| R5-D1-AC1 | Final decision states | States defined, including WAIT, REJECT and NO_TRADE |
| R5-D1-AC2 | Final decision states | Transitions documented |
| R5-D1-AC3 | Final decision states | Every decision carries a reason |
| R5-D2-AC1 | Conflict and agreement explanations | Each decision names agreeing and conflicting strategies |
| R5-D2-AC2 | Conflict and agreement explanations | Explanation text traceable to evidence |
| R5-D2-AC3 | Conflict and agreement explanations | Tests pass |
| R5-D3-AC1 | Calendar and event risk | Event windows applied per instrument |
| R5-D3-AC2 | Calendar and event risk | High-impact events trigger a veto or WAIT |
| R5-D3-AC3 | Calendar and event risk | Calendar data source documented |
| R5-D4-AC1 | Event veto tests | Missing calendar data fails closed |
| R5-D4-AC2 | Event veto tests | Vetoes logged with a reason |
| R5-D4-AC3 | Event veto tests | Tests pass |
| R5-D5-AC1 | WAIT, REJECT and NO_TRADE | Each state reachable and tested |
| R5-D5-AC2 | WAIT, REJECT and NO_TRADE | NO_TRADE is the safe default |
| R5-D5-AC3 | WAIT, REJECT and NO_TRADE | Reasons recorded |
| R5-D6-AC1 | Decision pipeline tests | Pipeline tested from data to final decision |
| R5-D6-AC2 | Decision pipeline tests | Edge cases covered |
| R5-D6-AC3 | Decision pipeline tests | All tests pass |
| R5-D7-AC1 | Strategy decision visibility | All four strategy decisions shown beside the combined decision |
| R5-D7-AC2 | Strategy decision visibility | No result dropped by the combination step |
| R5-D7-AC3 | Strategy decision visibility | Tests pass |
| R5-D8-AC1 | Phase 5 acceptance | Decision pipeline tests pass |
| R5-D8-AC2 | Phase 5 acceptance | Explanations reviewed on sample cases |
| R5-D8-AC3 | Phase 5 acceptance | Strategy visibility confirmed |

Thirty-nine criteria: 15 (R-Phase 4) + 24 (R-Phase 5).

## 2. Architecture (downstream of the frozen Phase 3 contracts)

```
explicit request (POST /api/decision/cycle or the dashboard button; no loop, no scheduler)
  -> DecisionCycleService.run(members <= 4)                     src/johanna/decision_cycle.py
     per member: MarketAnalysisService.analyse (unchanged)     -> envelope (T6 + suite)
                 coordinate(suite) (coordinator v2, unchanged)  -> preferred candidate (K1)
                 RiskService.assess(..., strategy_id=preferred) -> RE result (authoritative)
     once per cycle: exposure_read (unchanged contract) + account identity
     once per cycle: cached calendar snapshot (existing adapter/cache; on-demand only)
  -> opportunities.build_opportunity_set   (classification, cycle id, links)   R-Phase 4
  -> opportunities.assess_exposure / rank  (structural correlation tiers)      R-Phase 4
  -> event_risk.assess_calendar            (impact map, windows, coverage)     R-Phase 5 input
  -> final_decision.resolve                (downstream review state; lower-only) R-Phase 5
  -> decision_cycle_journal (schema v7 tables when installed; staged)          R-Phase 5
  -> API payload: four strategy decisions per member + combined decision
```

New layers only read existing outputs. They can prioritise, explain, restrict, downgrade or
refuse; they never change an RE status, never construct a trade, never authorise execution.

**Authority (DD-17).** The RE (`risk_engine.py`) remains the final authority for trade
construction and risk approval. R-Phase 5 does not supersede it. The resolver is the single
owner only of the *downstream* review state: it decides whether an RE-approved M15 proposal may
be presented to a human for manual review, and it may only keep or lower permission. It cannot
turn an RE `REJECTED` or `UNVERIFIED` result into anything reviewable, cannot alter an RE
status, and authorises no execution. The calendar assessment is an input to the resolver, not a
competing decision owner.

## 3. Opportunity acceptance criteria (R4-D1: measurable, deterministic, per-strategy and combined)

### 3.1 Per-strategy criteria (one strategy candidate)

A strategy result becomes an **opportunity record** when, in a member's analysis, its
`setup_status` is `qualified`, its direction is `bullish`/`bearish` and the coordinator v2
classification is not a defect. Each record keeps (DD-01): identity (`candidate_id`,
`strategy_id`, `strategy_version`, `parameter_set`), market context (`symbol`, `timeframe`,
`as_of_utc`, `context_id`, `snapshot_id`), RE assessment, strategy evidence
(`structure_reference`, `selected_level`, `reason_codes`, `cautions`), downstream assessments.

Classification (exactly one, deterministic):

| Condition (evaluated in order) | Classification | Actionable |
|---|---|---|
| Not the coordinator-preferred candidate, or coordination state ≠ `CANDIDATE_FOR_PHASE4_REVIEW` | `CANDIDATE_ONLY` (refusal reason = coordinator state / deferral reason) | no |
| RE result missing, malformed, or not bound to this candidate (symbol, timeframe, strategy, snapshot, candle) | `UNVERIFIED_RESEARCH` (binding reason) | no |
| RE status `REJECTED` | `REJECTED_RESEARCH` | no |
| RE status `UNVERIFIED`, or any other value | `UNVERIFIED_RESEARCH` | no |
| RE status `APPROVED_FOR_MANUAL_REVIEW` but its own validations contradict it (any rejection, unverified item, or mandatory area not `passed`) | `UNVERIFIED_RESEARCH` (status inconsistent) | no |
| RE `APPROVED_FOR_MANUAL_REVIEW`, consistent, timeframe ≠ M15 | `APPROVED_RESEARCH_ONLY` (DD-06) | no |
| RE `APPROVED_FOR_MANUAL_REVIEW`, consistent, timeframe = M15 | `ACTIONABLE` | **yes** |

### 3.2 Combined criteria (one opportunity cycle)

- 1–4 members (`symbol`, `timeframe`), unique after mapping to the supported pair; more than four,
  zero, duplicates, unsupported symbols or timeframes are refused explicitly (no truncation).
- `input_id` = SHA-256 over the sorted member keys with each member's `as_of_utc` and
  `snapshot_id` (or its failure marker); permutation invariant.
- **Every request is evaluated in full** (fresh analyses, RE assessments, exposure sample,
  calendar snapshot and resolution). `cycle_id` = SHA-256 over `input_id` and the
  decision-relevant outcome (final state, reason codes, presented opportunities, each
  opportunity's classification, RE status, validity and restriction codes, exposure status, M15
  completeness). Only an identical evaluation is a replay (idempotent in memory and in the
  journal: the observation count advances). A changed RE result, restriction, exposure, calendar
  or an expiry on the same candle is a different cycle, recorded on its own with its transition
  (independent review H1/M1, 5 Dec 2026).
- A member whose analysis fails is recorded as `incomplete` with its reason.
- **Completeness for actionable resolution uses M15 members only (DD-06; resume correction,
  4 Dec 2026).** `decision_complete` is true only when at least one M15 member exists and every
  M15 member is complete. An incomplete M15 member blocks `REVIEW_MANUAL` (`CYCLE_INCOMPLETE`,
  WAIT for the actionable opportunities). A failed or incomplete research-only member (H1, H4,
  D1) is recorded, shown and journalled (`completeness.incomplete_research`,
  `final_decision.research_notes` with code `RESEARCH_MEMBER_INCOMPLETE`), but it never blocks,
  downgrades or vetoes an M15 decision. Research records never enter the ranking and never
  create an actionable conflict; opposing research strategies are reported separately
  (`research_conflicting_strategies`, "context, not a veto"). A research-only cycle has no
  actionable opportunity and therefore resolves to `NO_TRADE`. The resolver re-derives M15
  completeness from the member rows (taking the role from the timeframe); it never trusts a
  supplied `complete`/`completeness` flag. `complete` (all members) is kept for display and the
  journal column.
- Links: exact-key duplicates (the coordinator's own key: symbol|timeframe|direction|candle|level
  edges), same symbol + direction overlaps (across timeframes or strategies), opposite-direction
  conflicts. All records are kept; links never delete.
- Ranking: actionable opportunities only, by (1) exposure tier (uncorrelated before correlated),
  (2) verified net R:R descending, (3) gross R:R descending, (4) fewer recorded cautions. Equal
  keys share one rank and are reported as a tie; there is no tie-break by symbol, strategy, id or
  order. Rejected/unverified/candidate-only/research-only records stay visible but unranked.
- Exposure: structural correlation only (same symbol, or a shared currency leg). Correlated
  opportunities move to the lower tier with an explanation; never rejected for it. Missing,
  stale, malformed or untrusted exposure blocks `REVIEW_MANUAL` (WAIT). Saved preferences
  `currency_exposure_limit_pct`, `correlation_limit`, `max_open_positions` are reported as
  "saved, not enforced" (Phase 7).

## 4. Final decision model (R-Phase 5)

| State | Meaning |
|---|---|
| `NO_TRADE` | No actionable opportunity (none qualified, or only candidate-only / rejected / unverified / research-only records). The safe default. |
| `WAIT` | An actionable opportunity exists, but a temporary restriction prevents manual review. |
| `REJECT` | An actionable opportunity is blocked by a non-temporary downstream restriction. |
| `REVIEW_MANUAL` | An RE-approved M15 opportunity passed every downstream restriction and may be reviewed by a human. **Not an order.** Johanna places no order. |

Restrictions per actionable opportunity:

| Code | Kind | Source |
|---|---|---|
| `CYCLE_INCOMPLETE` | temporary → WAIT | an M15 (decision) member failed or no M15 member is present (research-member failures are informational only) |
| `EXPOSURE_UNAVAILABLE` / `EXPOSURE_UNTRUSTED` | temporary → WAIT | DD-13 |
| `CALENDAR_EVENT_WINDOW` | temporary → WAIT | DD-18/20 |
| `CALENDAR_UNAVAILABLE` / `CALENDAR_STALE` / `CALENDAR_MALFORMED` / `CALENDAR_COVERAGE_INCOMPLETE` / `CALENDAR_UNCLASSIFIED_EVENT` | temporary → WAIT | DD-21/22/24 |
| `UNRESOLVED_CONFLICT` | non-temporary → REJECT | DD-09 (actionable opposite directions, same symbol) |
| `PROPOSAL_EXPIRED` | non-temporary → REJECT | RE `valid_until_utc` ≤ the cycle instant (DD-16) |
| `RANKING_UNAVAILABLE` | temporary → WAIT | a reviewable opportunity is missing from the ranking (malformed input; withheld, never picked arbitrarily) |

`NO_TRADE` reasons state M15 uncertainty explicitly: `DECISION_MEMBER_INCOMPLETE` (an M15 member
failed; whether it would have produced an opportunity is unknown) and `NO_DECISION_MEMBER` (a
research-only cycle). `NO_QUALIFIED_CANDIDATE` is used only when every M15 member is complete.
An evaluation failure outside the resolver gives `NO_TRADE` with `CYCLE_EVALUATION_FAILED`.

Per-opportunity outcome: any non-temporary restriction → `REJECT`; else any temporary → `WAIT`;
else `REVIEW_MANUAL`. Combined state: `REVIEW_MANUAL` if any opportunity reaches it (the best
rank group is presented; ties presented together), else `WAIT` if any, else `REJECT` if any,
else `NO_TRADE`. A final guard re-derives every `REVIEW_MANUAL` condition independently and
downgrades on any contradiction (lower-only).

### 4.1 Transitions (R5-D1-AC2)

- Every cycle is resolved from scratch; no prior state is an input to `resolve`.
- `WAIT` never becomes `REVIEW_MANUAL` by itself: there is no timer, loop or re-evaluation of an
  existing cycle. A later `REVIEW_MANUAL` needs a complete new cycle (new analyses, new RE
  assessments, new exposure sample, current calendar).
- An RE proposal is valid only until its `valid_until_utc` (the next candle close).
- A transition record (`from_state` → `to_state`, reasons) is written per cycle scope (the
  sorted member keys) for audit only; `from_state` is the previous recorded final state of the
  same scope, or `NONE`.

Allowed per-cycle states: `NONE → {NO_TRADE, WAIT, REJECT, REVIEW_MANUAL}` and any recorded state
to any state on a **new** cycle. A resubmitted identical cycle writes no new transition.

## 5. Economic calendar (R5-D3, R5-D4)

**Data source (R5-D3-AC3).** Forex Factory weekly JSON export
(`https://nfs.faireconomy.media/ff_calendar_thisweek.json`) through the existing
`ForexFactoryWeeklyJsonProvider` → `CachedEconomicCalendar` (max age 6 h, min fetch interval
6 h) → `WeeklySnapshotCache` (`{collector output}/calendar/snapshots/week-YYYY-MM-DD.json`).
Fetching happens only inside an explicitly requested cycle and only when
`integrations.calendar_enabled` **and** `integrations.forex_factory_authorized` are true;
otherwise the cache is read and nothing is fetched. No background refresh is started.

**Provider vocabulary (evidence: live fetch 2026-12-04 19:40:54 UTC, 106 events, week labelled
2026-11-30).** Impact labels observed: `High` (10), `Medium` (15), `Low` (81). Currency labels
observed (normalised upper-case by the adapter): `EUR USD GBP JPY AUD CAD NZD CHF CNY` and `ALL`
(raw `All`; the two observed rows are "OPEC-JMMC Meetings" and "OPEC Meetings", Medium).

**Impact mapping (exact, case-sensitive).** `High → high` (±30 min), `Medium → medium`
(±15 min), `Low → low` (no restriction). Any other value (including `high`, `Holiday`,
`Non-Economic`, empty, missing) is **unknown** and fails closed: a possibly relevant unknown-impact
event inside the widest window (±30 min) → WAIT.

**Currency relevance.** The broker symbol is mapped to the internal pair (`EURUSDc → EURUSD`
via the existing `supported_pair`); legs are the two ISO codes. An event applies when its
currency equals either leg. `ALL` is a provider label for events not tied to one economy; it is
treated as applying to **every** pair (never ignored, never mapped to one currency). A currency
outside the observed vocabulary, or a missing currency, is unclassifiable: inside a window with
a high/medium/unknown impact it gives WAIT.

**Windows.** An event restricts an opportunity when `[event − before, event + after]`
intersects `[cycle instant, proposal valid_until]` (boundaries inclusive). Restriction → WAIT.

**Freshness.** Fresh only if `0 ≤ now − retrieved_at ≤ 6 h` (the existing rule). Stale, missing
or unreadable data → WAIT, never "no events". An event with a missing time that is possibly
relevant with high/medium/unknown impact → WAIT.

**Coverage.** The export covers the Sunday–Saturday week in US Eastern time containing the
retrieval instant (evidence: the earliest observed event is Sunday 05:15 ET; no event lies
outside that week). Coverage is validated per snapshot: if any event lies outside the computed
week, coverage is treated as unknown (WAIT). The required interval
`[instant − 30 min, valid_until + 30 min]` must lie inside the covered week, otherwise WAIT.

## 6. Journal schema v7 (staged)

`SCHEMA_V7` adds `opportunity_cycle` (+ `opportunity_cycle_observation`), `opportunity_record`,
`exposure_assessment`, `calendar_restriction`, `final_decision`, `decision_transition`; every
table is append-only by trigger (observation rows may only advance). v1–v6 are unchanged.
`MIGRATIONS` (what the backend applies at start) is **unchanged at v6**; `MIGRATIONS_V7` adds
v7 for tests on temporary databases. On a v6 journal the decision journal reports
`not_installed` and writes nothing (the running decision is still returned and logged).
Registering v7 for production (and so migrating the production journal) needs separate approval.

## 7. Criterion traceability matrix

See §8 of the final handover in `docs/R_PHASE_4_5_IMPLEMENTATION_REPORT.md` for the evidence
columns (implementation location, tests, results, status). The matrix is maintained there so
that it reflects the final tested source.
