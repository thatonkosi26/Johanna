# Johanna Phase 3, Day 1: integrated four-strategy engine (roadmap 8 Dec 2026; done 2026-12-03)

**Status: COMPLETED, awaiting your independent review (not ACCEPTED).**

- Two small source changes were made, both in the orchestration layer.
- No strategy rule, parameter, version, coordinator rule, risk policy or execution permission changed.
- All test data is synthetic.

## 1. Initial audit (read-only, while Phase 2 Day 8 verification ran)

### 1.1 Existing architecture

| Layer | Module | Role |
|---|---|---|
| Shared context | `analysis/strategy_context.build_context` | One read-only `StrategyContext` (frozen dataclass, `MarketContext` views) built from the T6 result and capture. `context_identity` / `context_integrity` are content digests. |
| Strategy interface | `analysis/strategy_interface.evaluate_strategy` | The per-strategy boundary: registry `REGISTRY` (fixed order `STRATEGY_IDS`, documented as "never a priority"). Optional HTF requirements (none declared). `complete()` adds the contract fields. A result that breaks the contract, or was not built from the shared context, becomes `not_evaluable` with `contract_violation`. |
| Orchestrator | `analysis/strategies.evaluate_strategies` | Builds the context once, computes one context reference, evaluates all four strategies (even after one qualifies), verifies the context unchanged, and returns the suite. |
| Coordinator | `strategy_coordination.coordinate` | Reads the four results, never alters them. Handles agreement and conflict (conflict → `CONFLICT_NO_PREFERENCE`), duplicates, overlap, structural estimates, ranking (estimate meets minimum → higher ratio → fewer cautions; a tie → no preference; "strategy identity is never a tie-breaker"). Final states: `NOT_EVALUABLE`, `NO_CANDIDATE`, `CONFLICT_NO_PREFERENCE`, `CANDIDATES_TIED`, `BELOW_ESTIMATED_MINIMUM`, `CANDIDATE_FOR_PHASE4_REVIEW`. |
| Entry points | `market_analysis._strategies` (each analysis), `risk_engine` (re-coordinates the envelope's suite) | `_strategies` wraps the suite and coordination; any exception gives `{"status": "error"}` for the whole suite. |

### 1.2 Flow

1. T6 result and capture.
2. `build_context`.
3. `context_identity` and `context_reference`.
4. For each id in `STRATEGY_IDS`: `evaluate_strategy` → `_evaluate_with_requirements` → `s.evaluate` → `complete` → validate.
5. Context integrity check.
6. Suite.
7. `coordinate(suite)`.
8. Envelope `strategies = {status, suite, coordination}`.

### 1.3 Evidence per criterion before the change

| Criterion | Already satisfied | Gap |
|---|---|---|
| 1. Independent evaluation | Same shared read-only context for all four (`test_every_strategy_shares_one_context`); all four always evaluated (`test_all_four_strategies_are_always_evaluated_in_order`); each result keeps its identity and version; a context modification is detected at the end of the cycle. | **G1:** `EvaluationInputs.t6_result` was one mutable dict **shared by all four**, and no check covered it. A strategy altering it would change what later strategies (notably trend continuation, which maps from it) received, silently. **G2:** the context check ran only once at the end, so the strategy responsible was not identified. |
| 2. Failure isolation | A dict-shaped result breaking the contract → that strategy's `not_evaluable` (`contract_violation`) (`test_a_strategy_breaking_the_contract_never_reaches_coordination`); a refused market → every strategy `not_evaluable` and coordination `NOT_EVALUABLE`. | **G3:** an **exception** raised by any strategy, or a non-dict result such as `None` or a number (which crashed `complete()`), escaped the suite. `market_analysis` then reported `strategies.status = "error"`: **all four results were lost**, including the three healthy ones. |
| 3. No voting or priority | The coordinator has no vote count: any opposing qualified pair gives `CONFLICT_NO_PREFERENCE`. Ranking uses only estimates and cautions; a full tie gives `CANDIDATES_TIED`. Existing tests cover conflict, tie and duplicates. | No gap in behaviour. **G4:** no test showed the conclusion independent of order, or 2-vs-2 / 3-vs-1 conflicts. |

### 1.4 Proposed minimal changes (implemented, §2)

- **G1:** each strategy receives its own deep copy of the T6 result.
- **G2:** check the context after every strategy, naming the culprit; the whole cycle still fails closed.
- **G3:** a per-strategy failure boundary in `evaluate_strategy`, giving that strategy's own `not_evaluable` with `<prefix>evaluation_error`.
- **G4:** tests only.
- The coordinator stays **unchanged**: it already satisfies criterion 3.

## 2. Changes implemented

| File | Change |
|---|---|
| `src/johanna/analysis/strategy_interface.py` | `EVALUATION_ERROR = "evaluation_error"`. `evaluate_strategy` wraps the strategy's evaluation and `complete()` in `try/except Exception`. On an exception it returns, through the **existing** `not_evaluable` builder and `complete()`, that strategy's result with reason code `<first reason prefix>evaluation_error` (`tc_`, `br_`, `rr_`, `ls_`). Its summary reads "not evaluable: the strategy evaluation failed (Type: message)". The unknown-id `UnknownStrategyError` is still raised (a programming error). |
| `src/johanna/analysis/strategies.py` | The loop gives each strategy `dataclasses.replace(inputs, t6_result=copy.deepcopy(t6_result))` and checks `context_integrity` after **each** strategy. A modification raises `ContractError("... modified during the evaluation cycle (by <id>)")`, failing the whole cycle closed, since later strategies would have seen an altered context. |
| `tests/test_orchestration.py` (new) | 51 tests (§4). |

**Compatibility:**
- No new status: `not_evaluable` is existing.
- The reason code fits each strategy's existing vocabulary (`validate_result` accepts prefixed codes, as with `<prefix>htf_unavailable`).
- No new result or record field: decision records keep their fixed schema, and the error text is in `summary`.
- No version change. The journal fingerprint model is unchanged; `evaluation_error` appears only in cycles that previously produced **no** suite at all.
- Outputs of healthy cycles are identical: all existing strategy, record, identity, integration and version suites pass unchanged.

## 3. Semantics

**Evaluation.**
- One evaluation per strategy per cycle, in `STRATEGY_IDS` order.
- All four see the same context object (read-only) and equal, separate copies of the T6 result.
- A strategy evaluates even when another has qualified.
- Causal and closed-candle rules are untouched: the context comes unchanged from T6.

**Failure classes:**

| Failure | Result | Coordination |
|---|---|---|
| A strategy raises | That strategy: `not_evaluable`, `<prefix>evaluation_error`, no direction, no candidate. The other three are unchanged. | Complete set of four rows; the failed strategy is never a candidate. |
| A strategy returns an invalid result (a dict breaking the contract, a foreign context, or a non-dict) | That strategy: `not_evaluable`, `contract_violation` (dict) or `<prefix>evaluation_error` (non-dict). The others are unchanged. | Same |
| Shared market refused (T4/T6 not usable) | Every strategy's own input handling gives `not_evaluable` (never `evaluation_error`) | `NOT_EVALUABLE`, data quality `refused` (one suite-level conclusion) |
| Shared context cannot be built (malformed T6 input) | The suite raises; `market_analysis` reports `strategies.status = "error"` with the reason | None; nothing is fabricated |
| A strategy modifies the shared context | `ContractError` naming the strategy; the whole cycle fails closed | None |

**Coordinator behaviour (unchanged).**
- No voting.
- No identity or position priority.
- Conflicts surfaced with both sides listed.
- Duplicates kept as records.
- `NO_CANDIDATE` (no trade) is a normal outcome.
- Every state is non-actionable; Phase 4 remains the only risk authority.

## 4. Tests and results

`tests/test_orchestration.py` (51 tests, synthetic):

**Criterion 1:**
- each strategy is called exactly once, on the same context object, with equal but separate T6 copies;
- identity, version and one record per strategy;
- a strategy tampering with its T6 input changes no other result and not the caller's T6 result (×4);
- a strategy modifying the shared context fails the cycle naming it (×4);
- all 24 evaluation orders give identical results and an identical coordination outcome.

**Criterion 2:**
- each strategy raising in turn: an explicit `not_evaluable` with `<prefix>evaluation_error`, the other three identical to the baseline, the complete set coordinated, never a candidate (×4);
- invalid results (`None`, text, a forged dict, a number) for each strategy (×16);
- the only qualified strategy failing gives `NO_CANDIDATE`, not a substitute;
- all four failing gives four explicit results;
- a refused shared context gives a suite-level `NOT_EVALUABLE`, not four evaluation errors;
- a malformed T6 input gives a suite error with nothing fabricated.

**Criterion 3:**
- 2v2, 3v1 and 1v3 conflicts → `CONFLICT_NO_PREFERENCE` in all 24 orders, both sides represented, nothing removed;
- a single candidate in each of the four positions wins in every order;
- equal candidates tie for all six pairs in every order;
- the better estimate is preferred in every order;
- `NO_CANDIDATE` remains valid;
- the coordinator never alters or drops a result.

**Mutation check (the tests are not vacuous):** with the two source files temporarily restored to their pre-change versions (then restored; hashes verified), **33 of 51 failed**: every G1, G2 and G3 test. The 18 criterion-3 and invalid-context tests passed, confirming those properties already held. One pre-change failure (the order test) was contamination from G1 itself: a tampering test had altered the shared fixture. Run alone on the pre-change source, the order test passed (`logs/mutation_order_isolated.log`).

### 4.1 Verification

**A. Original Day 1 verification (2026-12-03, overlapping other suites):**

| Check | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Focused (orchestration, strategy, coordination, journal, risk) | 694 passed, exit 0 | 694 passed, exit 0 |
| Full regression | **1 failed, 1 error**, 4,282 passed, 1 skipped, exit 1 (31 min 37 s). `test_browser_trades.py::test_link_without_a_recorded_trade_explains_and_creates_nothing`: ConnectionAbortedError during page load; at teardown Edge did not exit even after kill (TimeoutExpired) | **1 failed**, 4,282 passed, 1 skipped, exit 1 (39 min 30 s). `test_browser_smoke.py::test_late_answer_for_an_old_selection_cannot_overwrite_the_chart`: `ERR_NO_BUFFER_SPACE` loading `data.js`, sign-in form timeout |
| Feature-freeze gate | 345, PERMITTED, exit 0 | 345, PERMITTED, exit 0 |
| Ruff check / format | clean | — |
| Tree check | TREE_CHANGED: only `closure.py`, from the concurrent, approved D-C2 comment-only edit | — |

**B. Pre-Phase-3 baseline (consolidated cycle, 2026-12-03, strictly sequential):**
- Python 3.13.3: **1 failed**, 4,282 passed, 1 skipped, exit 1 (38 min 05 s). `test_browser_account.py::test_zero_values_are_distinct_from_unavailable`: CDP WebSocket `TimeoutError` while waiting for `document.readyState` during sign-in page load.
- Python 3.11.8: **stopped incomplete** at about 6% (14:23 UTC) on your instruction, before the Phase 3 implementation. No 3.11 result, gate, Ruff or tree check exists for this baseline.

Because this run was sequential, the earlier hypothesis that overlapping suites caused the browser failures is **not supported**. Isolated reruns are diagnostic only and never replace a failed full run. **Neither full run passed, so AC-ENG-8 was not met by Day 1's own verification.**

**C. Final Phase 3 verification:** see `JOHANNA_PHASE3_IMPLEMENTATION.md` §6. That cycle covers this Day 1 code together with the rest of Phase 3.

## 5. Known limitations

- **L1, a failure is local:** when one strategy fails, the coordinator still ranks the others. If the failed strategy would have produced an opposing qualified result, that conflict is not visible. This is the existing semantics for every `not_evaluable` (for example missing ATR for one strategy). Whether a strategy failure should block preference (fail closed at coordination) is **a decision for you** (D-ORCH-1); the coordinator is unchanged. **Update 2026-12-04:** D-ORCH-1 was decided (K1, Policy A). Coordinator v2 gives `EVALUATION_INCOMPLETE` and blocks every preference when a strategy fails, and Phase 4 independently refuses (`JOHANNA_PHASE3_IMPLEMENTATION.md` §3.6). L1 no longer applies to new coordinations.
- **L2, the strategies must not hold state:** isolation covers the T6 input and the shared context. A strategy holding module-level mutable state could still affect itself across cycles. None does (pure functions), but no runtime guard exists.
- **L3, shadow and risk use this path:** shadow evaluation and Phase 4 consume the same suite. They inherit the isolation; no separate change was made.
- **L4, Phase 2 not yet accepted:** Phase 2 acceptance is pending (Day 8, feature freeze not declared). This work does not depend on it: it changes no feature, T1–T6 behaviour or strategy rule.
- Parameters are provisional and unvalidated. Synthetic data only.

**Safety.**
- Execution **DISABLED**; shadow scheduler **OFF**.
- No MT5 or broker contact, no orders.
- No backend restart or deployment. The running backend, PID 35416, does not load these changes.
- No production data or journal access, no datasets or replay, no Git, no unrelated process stopped.
- Credentials unchanged.
