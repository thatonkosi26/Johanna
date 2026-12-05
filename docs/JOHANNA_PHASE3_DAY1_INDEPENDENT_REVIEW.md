# Johanna — Phase 3 Day 1 Independent Review (2026-12-03)

**Scope:** an independent review of Phase 3 Day 1 (four-strategy orchestration), done under the consolidated work-cycle brief of 2026-12-03.
**Status: REVIEW ONLY.** Day 1 is **not** accepted by this document; acceptance is your decision. Day 2 has not started.

**Method:**
- read the source;
- ran a new, independent probe (`day1_independent_probe.py`, which is not part of the test suite and was written for this review);
- ran full sequential regression on Python 3.13.3 and 3.11.8.

No source, test or safeguard was changed during this review.

## 1. Code under review (sha256, unchanged during this cycle)

| File | sha256 |
|---|---|
| `src/johanna/analysis/strategy_interface.py` | `669db6fd4c95d775889bd434b759832ba92af44481a618dbf652704c5002a876` |
| `src/johanna/analysis/strategies.py` | `69b19354b6df73188461ada0d13361ccae049af13b7b04f2573c89f6bc1bfa14` |
| `src/johanna/strategy_coordination.py` (coordinator; predates Day 1, reviewed for the coordination criteria) | `9b6d5dc8160312fc6872c5ca95f7c26bc6cf986f9638556b632c8373511d8aef` |

## 2. Review criteria and findings

| # | Criterion | Finding | Evidence |
|---|---|---|---|
| C1 | Independence of the four strategies | **Met.** Each strategy is evaluated separately, in registry order, on its own deep copy of the T6 result. No strategy reads another's output | Probe P1, P10; `tests/test_orchestration.py` |
| C2 | Failure isolation | **Met.** If any one strategy raises, that strategy alone becomes `not_evaluable` with `<prefix>evaluation_error`, and the other three records are byte-identical to the baseline. The failed strategy is never a candidate. Mutation of the shared input by one strategy is detected (context integrity check, `ContractError` naming the culprit) | Probe P6–P9 (each of the four), P10 |
| C3 | Shared context | **Met.** One T6 result and one validated context feed all four. The caller's T6 result is unchanged after evaluation | Probe P10 |
| C4 | Attributable identity, version, status and evidence | **Met.** Each record carries strategy id, strategy version, status from the contract vocabulary, and reason codes/evidence. There is exactly one valid record per strategy | Probe P2–P4 |
| C5 | No voting, priority, arbitrary score, silent dropping or fabricated success | **Met, with a clarification.** There is no vote and no fixed strategy priority; identity never decides (`strategy_coordination.py:225`). There *is* a deterministic ranking among same-direction candidates, using the published `RANKING_CRITERIA`: (meets the Phase 4 minimum, estimated structural reward-to-risk ratio, fewer cautions). It is a documented, derived criterion, not an arbitrary score. Every strategy's row is kept (`individual_results_preserved`); non-qualified results are listed in the reasons; deferred candidates are listed with a reason. A candidate is never a trade: Phase 4 still constructs it, and with empty `COST_TERMS` every proposal is `UNVERIFIED` | `strategy_coordination.py:95-259` |
| C6 | NOT_APPLICABLE / NOT_EVALUABLE / rejection / qualified / NO_TRADE stay distinct | **Met.** The four statuses stay separate in each record. T6 `NO_TRADE` (R1, stale market) gives every strategy `not_evaluable` through its own input handling (not `evaluation_error`) and coordination `NOT_EVALUABLE`. That is distinct from `NO_CANDIDATE`, where the strategies were evaluated and none qualified | Probe P11; baseline shows qualified / not_qualified / not_applicable side by side |
| C7 | Deterministic coordinator that does not silently resolve conflicts | **Met.** Identical inputs give identical suite and coordination output (P5). Opposing qualified directions give `CONFLICT_NO_PREFERENCE` with both directions surfaced and every candidate deferred (`:177-191`). Equal scores give `CANDIDATES_TIED`, with no preference (`:226-239`). A best estimate below the minimum gives `BELOW_ESTIMATED_MINIMUM` (`:210-223`) | Probe P5; source |

## 3. Independent probe results

Log: `day1_independent_probe.log`. **11 PASS, 0 FAIL, exit 0.**
- Baseline: T6 R7 `TRADE_CANDIDATE`.
- Statuses: TC qualified, BR not_qualified, RR not_applicable, LS not_qualified.
- Coordination: `CANDIDATE_FOR_PHASE4_REVIEW`.

The first probe run reported FAIL because of a defect **in the probe itself**: it read the T6 fields at the top level, but they are nested under `["decision"]`. The probe was corrected and re-run. The first run's log is kept unchanged as `day1_independent_probe_run1_probe_bug.log`. No product code was involved.

## 4. Observations (no change made; recommended for later)

- **O-1:** if a strategy's exception message embeds an object address, the `evaluation_error` summary, and therefore the record id, differs between runs. Determinism holds for ordinary inputs, not for that error text. Recommendation: sanitise exception text before it enters the summary.
- **O-2:** among deferred entries with equal scores, the order follows the input order. The input is always `STRATEGY_IDS` order, so in practice this is cosmetic.
- **O-3:** the coordinator's `_estimate` does not itself check that price and ATR are finite; it relies on upstream ATR validity and window validation. This predates Day 1.

## 5. Regression (full runs)

| Run | Python 3.13.3 | Python 3.11.8 |
|---|---|---|
| Original Day 1 run (overlapping other suites) | 1 failed, 1 error, exit 1 | 1 failed, exit 1 |
| Pre-Phase-3 baseline (sequential) | 1 failed (`test_browser_account.py::test_zero_values_are_distinct_from_unavailable`), 4,282 passed, 1 skipped, exit 1, 38 min 05 s | **Stopped incomplete** (about 6%) on your instruction, before the Phase 3 implementation |
| Final Phase 3 cycle (covers Day 1 code) | See `JOHANNA_PHASE3_IMPLEMENTATION.md` §6 | See `JOHANNA_PHASE3_IMPLEMENTATION.md` §6 |

The Day 1 source (`strategies.py`) is unchanged since Day 1. Phase 3 changed `strategy_interface.py` once, adding the O-1 address masking that this review recommended (§4).

## 6. Browser investigation

Every full-run failure so far is in a headless-browser test, and each is a different test. Grouped by symptom:

| Symptom | Where | Status |
|---|---|---|
| `ConnectionAbortedError` during page load; Edge did not exit at teardown | Day 1, 3.13 | Cause unconfirmed |
| `ERR_NO_BUFFER_SPACE` loading `data.js` | Day 1, 3.11 | Socket-resource exhaustion suspected, **unconfirmed**: TIME_WAIT reached 2,089 in a later run without that error |
| CDP WebSocket `TimeoutError` waiting for `document.readyState` | Baseline, 3.13 | Cause unconfirmed |
| `ERR_NETWORK_CHANGED` aborting module loads | Final cycle, 3.13 (2 tests) | **Strongly supported environmental cause:** Wi-Fi disconnects at 14:51:42 and 14:54:18 UTC coincide with the failures |

- **Overlap hypothesis:** the earlier idea that overlapping suites caused these is **not supported**. The baseline failed while running alone.
- **Isolated reruns:** all five failed tests pass in isolation on both Pythons. That is diagnostic only.
- **Code and timeouts:** no test, timeout or harness code was changed.
- **Code defect:** nothing found shows one in the product. The harness surfaces OS-level network and socket disturbances as test failures, which is fail-safe behaviour for a test.

## 7. Verdict

**Day 1 review criteria C1–C7: all met** on source review and the independent probe (11/11).

**Recommendation: Day 1 is ready for your acceptance only if the required regression gate is met.** Whether it is met is stated in `JOHANNA_PHASE3_IMPLEMENTATION.md` §6.5.

This review does **not** accept Day 1. Acceptance is your decision.

**Open decisions:**
- **D-ORCH-1:** should a strategy failure block preference at coordination?
- **Breakout version:** should the Phase 3 correction to breakout's unusable-breach classification carry a version change?
