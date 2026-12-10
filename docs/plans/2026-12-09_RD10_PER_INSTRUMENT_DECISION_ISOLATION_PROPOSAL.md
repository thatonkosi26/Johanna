# RD-10: per-instrument decision isolation — contract-change proposal and impact analysis

**Status:** **APPROVED IN PRINCIPLE by the owner (2026-12-09). Owner decisions resolved
(§9). Implementation DEFERRED.** No code, test or schema has been changed for RD-10.

**Prepared:** 2026-12-09, by Claude.

**Independent review:** outstanding (RD-13).

**Authority:**

- Decision RD-10 (`JOHANNA_ROADMAP.md` §23) approves changing the cycle-level WAIT contract.
  Implementation waits until this proposal and its acceptance tests are documented and reviewed.
- Sequencing (RD-16 and the RD-10 decisions):
  1. complete the authorised UI/UX transformation and file restructure;
  2. complete the deferred Phase 7 independent reviews and acceptance decisions;
  3. revisit this proposal against the restructured code;
  4. implement it and run A1 to A16 plus a full regression.

---

## 1. The current contract (accepted with R-Phase 5, 2026-12-05)

### Completeness

`opportunities.decision_completeness(members)` computes `decision_complete`:

- it is true only when at least one M15 member exists **and every M15 member is complete**;
- research-only members (H1, H4, D1) never affect it (DD-06).

### Where the rule is enforced

The rule is applied in two independent places in `intelligence/final_decision.py`, both
re-derived from the member rows rather than trusted from a flag:

1. **`_restrictions`:** adds the restriction `CYCLE_INCOMPLETE` to **every** actionable
   opportunity in the cycle. The recorded rationale: *"a missing M15 member could have produced a
   conflicting or better opportunity"*.
2. **`_review_guard`:** the defence-in-depth re-check refuses REVIEW_MANUAL when
   `decision_complete` is false.

### Effect

If any M15 instrument fails, every instrument's actionable opportunity is restricted, and the
cycle resolves to WAIT. If no M15 member is complete, it resolves to NO_TRADE.

### Evidence

`tests/test_r45_cycle_completeness.py::test_an_incomplete_m15_member_fails_closed`: EURUSD has a
valid buy and GBPUSD fails; the result is WAIT with `CYCLE_INCOMPLETE`.

---

## 2. Why the contract exists, and what RD-10 changes

The rule protects two properties:

- **(a) Portfolio exposure assessment:** a missing instrument's opportunity cannot be correlated
  against the others.
- **(b) Ranking completeness:** the missing instrument might have produced a better or
  conflicting opportunity.

RD-10 keeps (a) through explicit, conservative portfolio controls. For (b), it accepts that
ranking covers only the instruments analysed successfully, and records that limitation on every
decision.

### Proposed rule

An instrument whose analysis fails can produce no decision. Each successfully analysed instrument
still passes through cross-instrument coordination, portfolio intelligence and the Risk Engine,
as long as the failure is classified as **instrument-level**. Portfolio-level and system-wide
failures keep the cycle fail-closed.

---

## 3. Failure classes (the core of the change)

| Class | Examples | Effect on the cycle |
|---|---|---|
| **Instrument-level** | That instrument's bars missing or stale; T4 window invalid; strategy suite unusable; symbol specification malformed or unavailable; analysis exception confined to one member | The failed instrument produces **no opportunity and no decision**. It is reported with its reason. The other instruments continue. Every surviving decision carries `PARTIAL_UNIVERSE` (§5) |
| **Portfolio-level** | Exposure sample unavailable or untrusted; existing exposure that cannot be classified by currency leg; the account currency unit unconfirmed; correlation inputs missing for a surviving instrument; the failed instrument shares a currency leg with an open position whose risk cannot be bounded | **Every** actionable opportunity is restricted (existing `EXPOSURE_*` codes, plus the new `PORTFOLIO_INCOMPLETE`). Fail-closed, as today |
| **System-wide safety** | Broker clock unverifiable; MT5 worker or terminal unavailable for all members; journal refused; emergency stop engaged; account identity changed during the cycle; Risk Engine version or policy mismatch | The whole cycle resolves to NO_TRADE or WAIT, as today. No partial result |

**Classification rule (owner decision 2):**

Classification is derived on the server from the member's recorded failure reason, using this
closed allowlist. These are the **only** instrument-level reasons:

1. missing or stale M15 bars for that one instrument;
2. an invalid T4 window for that one instrument;
3. an unusable strategy suite for that one instrument;
4. a malformed or unavailable instrument specification for that one instrument;
5. an exception **demonstrably confined to that one instrument**.

**Category 5 is implemented narrowly:**

- It applies only to typed failures raised inside that instrument's own analysis call, with a
  recorded origin.
- That origin must show no involvement of shared state, account data, exposure or portfolio
  calculations, the MT5 worker or session, the journal, or any other instrument.
- **No broad exception handler may classify a failure as instrument-level.** A generic
  `Exception` caught at the member boundary is recorded, but classified **portfolio-level**.

**Everything else fails closed:** any unrecognised, ambiguous or potentially shared failure is
portfolio-level.

The classification, its allowlist entry and its evidence (failure type and origin) are recorded
on the member row.

---

## 4. Invariants that must hold after the change

1. A failed instrument never has an opportunity, a Risk Engine assessment, a plan or a decision
   other than "not assessed".
2. Each surviving instrument passes through, unchanged:
   - coordinator v2;
   - the opportunity set (ranking, links and conflicts);
   - structural correlation against trusted exposure;
   - the Risk Engine, including the correlated-risk limit and allocation;
   - the calendar assessment;
   - `final_decision.resolve`;
   - `_review_guard`.
3. **Conservative exposure for the missing instrument (owner decision 1).**
   - A failed instrument is **never treated as having zero potential exposure**.
   - If it shares a currency leg with a surviving opportunity, the portfolio layer adds a
     defensible, conservative **upper bound** on the missing instrument's possible exposure:
     its maximum permitted per-trade risk under the Risk Engine policy, in whichever direction
     of each shared currency leg is most adverse to the surviving opportunity.
   - The correlated-risk limit is evaluated with that bound included, so it can **never become
     more permissive because an instrument failed**.
   - The surviving decision also carries the informational note `PARTIAL_UNIVERSE_CORRELATION`.
     **The note does not replace the quantitative adjustment.**
   - **If the bound cannot be established reliably**, the situation is reclassified as a
     **portfolio-level failure** and fails closed (`PORTFOLIO_INCOMPLETE`). Examples: the
     missing instrument's specification or its tick value is unknown; the account unit is
     unconfirmed; the currency legs cannot be classified.
4. Research-only members keep DD-06 behaviour: they never block, downgrade or veto.
5. **Unchanged:** NO_TRADE as the default, the execution hard-disable, the authority order and
   the `COST_TERMS` fail-closed behaviour.
6. The cycle id stays deterministic and permutation-invariant. A failed member's failure marker
   remains part of the id input, as today.

---

## 5. Representation, journalling and audit

| Item | Today | Proposed |
|---|---|---|
| Member row | `status`, `reason` | Adds `failure_class` (`instrument`, `portfolio`, `system`) and `failure_class_source` |
| Completeness block | `decision_complete`, `incomplete_decision`, `incomplete_research`, `rule` | Keeps all of these fields (for history), and adds `decision_universe` (instruments analysed and failed, with class) and `isolation_rule`. `decision_complete` keeps its meaning; a new `decision_isolated` says whether isolation applied |
| Restriction codes | `CYCLE_INCOMPLETE` on every actionable opportunity | `CYCLE_INCOMPLETE` only for portfolio- or system-level failure. New informational `PARTIAL_UNIVERSE` (not a restriction) on every surviving decision. New restriction `PORTFOLIO_INCOMPLETE` |
| Final state | One cycle state from the opportunities: NO_TRADE, WAIT, REJECT or REVIEW_MANUAL | Same four states; per-opportunity states already exist. **No new state value** |
| Journal (v7, staged and not migrated) | `final_decision.state` CHECK allows the four states; the cycle and opportunity tables hold JSON | No CHECK change is needed for states. Restriction codes and the new member fields go into the existing JSON columns. **To verify before implementation:** that no CHECK constrains restriction codes. The v7 migration itself still needs separate approval |
| Outcome fingerprint (`outcome_cycle_id`) | Includes `decision_complete` and the restriction codes | Will also include `decision_isolated` and the failure classes. Recorded cycle ids from before the change stay valid. A resubmitted pre-change cycle is recomputed under the new contract and gets a new id; this is documented and tested |
| Transition records | Per cycle scope | Unchanged; the scope is the requested member set |
| UI | Admin Decision Cycle page shows "M15 complete/incomplete"; Trading page ranked table | Show each instrument's analysis status and failure class; show the `PARTIAL_UNIVERSE` note on surviving decisions; never present a failed instrument as NO_TRADE without its failure reason |
| Audit | Cycle record | The isolation decision, each class and the rule version are recorded in the cycle record |

**Contract versioning (owner decision 3).** The existing convention is integer module versions:
`OPPORTUNITY_SET_VERSION`, `FINAL_DECISION_VERSION`, `DECISION_CYCLE_VERSION` (all 1 today) and
`COORDINATION_VERSION` (2). They are recorded on each record, and `OPPORTUNITY_SET_VERSION` is
already an input to `cycle_id`. Following that convention:

- `OPPORTUNITY_SET_VERSION` 1 → **2**: member rows carry failure classes, and the completeness
  block changes.
- `FINAL_DECISION_VERSION` 1 → **2**: the isolation rule and the new codes.
- `r5.1-isolation` is recorded only as a descriptive label (`contract_label`) beside the integer
  versions. It is never the identifier.

**Cycle identity:**

- The new versions and the isolation outcome (`decision_isolated`, the failure classes) are
  inputs to `cycle_id` and `outcome_cycle_id` for new cycles.
- Historical records and their original cycle ids are **never changed**.
- The journal writes are plain INSERTs, verified 2026-12-09: there is no `OR REPLACE`, upsert or
  `ON CONFLICT`. A new-contract cycle therefore gets a new id and cannot overwrite, merge with or
  be mistaken for a historical record.
- Reprocessing identical inputs under the new contract may produce a different cycle id; this is
  expected and documented.
- The audit trail distinguishes old and new semantics by the recorded versions on every record.

---

## 6. Affected components (complete list from the repository, 2026-12-09)

### Source

- `src/johanna/intelligence/opportunities.py`:
  - `decision_completeness`, `COMPLETENESS_RULE`;
  - `outcome_cycle_id`;
  - member row construction;
  - `validate_members` (unchanged).
- `src/johanna/intelligence/final_decision.py`:
  - `_restrictions` (`CYCLE_INCOMPLETE`);
  - `_review_guard`;
  - research notes;
  - the explanation text;
  - the restriction code list.
- `src/johanna/intelligence/decision_cycle.py`: member failure recording (the source of the
  failure reason and its class); the persistence payload.
- `src/johanna/persistence/decision_journal.py` and the v7 tables in `journal_store.py`: the
  JSON payloads (no schema change expected; to verify).
- `src/johanna/backend/control.py`: `_ranked` and `_prepare_plans`. Plans must never be created
  for failed instruments; they already require REVIEW_MANUAL per opportunity.
- `src/johanna/web/admin/decision_cycle.js` (the completeness display) and
  `src/johanna/web/trader/trading.js` (the ranked table).

### Tests that encode the current contract (to be revised, never deleted)

- `tests/test_r45_cycle_completeness.py`, especially `test_an_incomplete_m15_member_fails_closed`
  and `test_a_missing_m15_member_gives_no_trade`.
- `tests/test_r45_final_decision.py` (the completeness monkeypatch near line 330).
- `tests/test_r45_pipeline.py`, `tests/test_r45_review_corrections.py`, `tests/test_r45_opportunities.py`:
  the cycle id and completeness expectations.
- Browser tests of the decision cycle page that assert the completeness text.

### Replay and research

- The historical replay framework covers TC only and does not call `final_decision`. **No replay
  assumption is affected.** A future four-strategy replay (§8.3) must use the post-change
  contract and record its version.
- Shadow evaluation (H1/H4/D1, TC2) does not use the decision cycle. Not affected.

### Documents

- `JOHANNA_ROADMAP.md` §8.4 and §8.10.
- The R-Phase 4/5 design and acceptance records: an addendum, not a rewrite.
- The ledger L3 and L4 notes.

---

## 7. Regression and acceptance criteria (proposed tests)

All tests run through the real `DecisionCycleService`, the real Risk Engine over FakeMT5, the
opportunity set and the resolver, with synthetic test-only cost terms.

| # | Test | Expected |
|---|---|---|
| A1 | EURUSD M15 valid buy; GBPUSD M15 instrument-level failure (stale bars) | EURUSD proceeds through the full pipeline; it can reach REVIEW_MANUAL with `PARTIAL_UNIVERSE`; GBPUSD has no opportunity, plan or decision, and is reported with class `instrument` |
| A2 | As A1, but the failure reason is unrecognised | Treated as portfolio-level; `CYCLE_INCOMPLETE`; WAIT (fail closed) |
| A3 | As A1, but exposure is untrusted | All restricted (`EXPOSURE_UNTRUSTED`); WAIT |
| A4 | Broker clock unverifiable (system-wide) | No partial result; behaviour as today |
| A5 | Failed instrument shares a currency leg with the surviving opportunity (EURUSD survives, GBPUSD fails, open USD exposure) | The correlated-risk limit is assessed conservatively; never looser than with both instruments complete |
| A6 | All M15 members fail | NO_TRADE, as today |
| A7 | Research-only member failures alone | Unchanged DD-06 behaviour |
| A8 | Determinism | The same inputs give the same cycle id and decisions in any member order |
| A9 | Journal round-trip (temporary v7 journal) | Member classes, `PARTIAL_UNIVERSE`, contract version and isolation rule are persisted and read back |
| A10 | Plans | Assisted mode never creates a plan for a failed instrument; surviving plans carry the partial-universe note |
| A11 | Isolation | Two instruments with distinct synthetic data produce no shared levels, evidence or specifications in either member row |
| A12 | Regression | The full suite on both interpreters; every test revised for the new contract is listed with its old and new expectation in the implementation report |
| A13 | Exposure bound cannot be established (the failed instrument's specification is unknown, it shares a leg with the survivor) | Reclassified portfolio-level; `PORTFOLIO_INCOMPLETE`; fail closed |
| A14 | The correlated-risk limit is never more permissive after a failure | For a grid of exposures, the limit outcome with one instrument failed is never looser than with it complete at its maximum permitted risk in the adverse direction |
| A15 | Category 5 narrowness | A generic exception raised outside the instrument's own typed analysis path (shared state, account read, exposure, journal) is classified portfolio-level; only a typed, origin-recorded per-instrument failure is instrument-level |
| A16 | Historical identity | Cycles recorded under version 1 keep their ids and payloads byte-for-byte; the same inputs under version 2 produce a new id; nothing is overwritten or merged; the version is visible on both records |

### Acceptance

- A1 to A16 pass.
- Independent review of the classification allowlist and of invariant 3 (RD-13).
- An owner decision recorded.

---

## 8. Open points for the owner

All three were resolved on 2026-12-09 (§9).

## 9. Owner decisions (2026-12-09)

| # | Decision | Applied in |
|---|---|---|
| 1 | **Conservative exposure assumption plus `PARTIAL_UNIVERSE_CORRELATION` approved**, with conditions: never treat a failed instrument as zero exposure; include a defensible upper bound (shared legs and direction); fail closed as portfolio-level if it cannot be bounded reliably; the correlated-risk limit never becomes more permissive; the note does not replace the quantitative adjustment | §4 invariant 3; tests A5, A13, A14 |
| 2 | **Initial instrument-level allowlist approved** (five categories). Category 5 is narrow: only failures demonstrably isolated from shared state, account data, portfolio calculations and other instruments. No broad exception handling may classify a failure as instrument-level; anything unrecognised, ambiguous or potentially shared is portfolio-level | §3; tests A2, A15 |
| 3 | **Use the existing contract-versioning convention** (integer module versions; `r5.1-isolation` as a label only). Historical records and ids stay unchanged; the new version and isolation outcome enter new cycle identity; reprocessing may give a new id but never overwrites, merges or misidentifies history; the audit trail distinguishes the semantics | §5; test A16 |

**These decisions resolve the proposal's open points. They do not authorise implementation.**
Implementation follows the sequence at the top of this document. Independent review stays
outstanding (RD-13). No execution, MT5, scheduler, `COST_TERMS`, journal migration, deployment,
dependency or Git restriction changes.
