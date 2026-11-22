# Johanna — Outstanding Work Register

**As of:** 2026-11-21 (updated after the EURUSDc c2 correction and replay safeguards; earlier rows from 2026-11-20 unless marked) · **Maintained with:** `docs/JOHANNA_CURRENT_STATUS.md`
**Companion reports:** `docs/JOHANNA_TODAY_WORK_REPORT.md`, `docs/JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md`

## State vocabulary

| State | Meaning |
|---|---|
| **COMPLETE AND VALIDATED** | Implemented and passed the required validation |
| **IMPLEMENTED, VALIDATION PENDING** | Code exists; required validation incomplete or not clean |
| **DOCUMENTED, IMPLEMENTATION PENDING** | Specified; no code |
| **PROPOSED, NOT APPROVED** | Idea or recommendation awaiting your decision |
| **BLOCKED** | Cannot proceed without a specific approval or evidence (named) |
| **NOT STARTED** | — |

"Deployed" is stated separately: a validated item may be undeployed, and a deployed item may still await acceptance.

## 1. Work ledger

| # | Item | State | Deployed? | Blocker / next action |
|---|---|---|---|---|
| 1 | P6.2b.8 shared structural-target contract (TC6 + Phase 4) | **IMPLEMENTED, VALIDATION PENDING**: functional tests pass in all 24 runs; 3-consecutive-clean met on Python 3.13 (end of day), unmet on Python 3.11 because of browser page-load intermittents only | **Yes**, user restart 2026-11-20 08:21 UTC | Your formal acceptance; a decision on the browser intermittents (#5) |
| 2 | B7.2 frontend shell | IMPLEMENTED, VALIDATION PENDING (same full-suite caveat) | **Yes** (same restart) | Fill the `docs/B72_IMPLEMENTATION_REPORT.md` placeholders |
| 3 | P6.2b.9 browser connection backlog (`request_queue_size = 64`) | IMPLEMENTED, VALIDATION PENDING (refusals eliminated, 6 → 0; PARTIAL report) | **Yes** (same restart) | Your review of the P6.2b.9 report |
| 4 | P6.2b.10 clock-deterministic risk tests (7 tests + 17 boundary tests) | **COMPLETE AND VALIDATED** (time-shift sweep, 13 instants × 2 Python versions; full suites) | Test-only | — |
| 5 | Windows/Edge `ERR_NO_BUFFER_SPACE` browser intermittents | **BLOCKED (decision)**: no application defect found; occurs with parallel **and** sequential runs (5 page-load timeouts in 6 sequential runs) | — | Decision D1 (§3) |
| 6 | Midnight-boundary risk tests (deals timed from the real clock; failed within 60 s after 00:00 UTC) | **COMPLETE AND VALIDATED** (10 tests pinned, test-only; harness 0 failures at 00:00:05/30/59 UTC on both versions; full suites in the deployment report §5.3) | Test-only | — |
| 7 | Trend-continuation non-gating diagnostics (`strategy_diagnostics`: TC-I1 + measurement parts of TC-I4…I10) | **IMPLEMENTED, VALIDATION PENDING**: 39 tests pass in every run; full-suite criterion met on 3.13, unmet on 3.11 (browser intermittents only) | **No**: needs a backend restart (no migration) | Your restart when convenient (D3) |
| 8 | Four-strategy specification, acceptance criteria, research register | **COMPLETE** (documentation; spec §J implementation status) | n/a | Your review |
| 9 | Strategy 2 breakout and retest: executable implementation | **IMPLEMENTED (source), TESTED (synthetic)** 2026-11-21 on provisional parameters; not validated, not deployed | — | Approve or replace provisional BR values; historical evaluation |
| 10 | Strategy 3 range reversal: executable implementation | **IMPLEMENTED (source), TESTED (synthetic)** 2026-11-21 on provisional parameters | — | Approve or replace provisional RR values; cost evidence for width viability |
| 11 | Strategy 4 liquidity sweep: executable implementation | **IMPLEMENTED (source), TESTED (synthetic)** 2026-11-21 on provisional parameters; RQ-LS-6 provisionally resolved (sweep extreme) | — | Confirm RQ-LS-6 and RQ-LS-3 resolutions; approve LS values |
| 12 | TC-I2 baseline offline replay (all 9 combinations) | **EURUSDc H1: READY FOR YOUR REVIEW** (c2 dataset and safeguards, 2026-11-21); **other 8 combinations: BLOCKED (data)**; **no replay run, no registration** | — | EURUSDc H1: your review of `EURUSDc_H1_baseline_v1_c2_pre_replay_readiness_report.md`, then separate approvals (D11). Others: exports (D4a) |
| 24 | Replay hardening:<br>• F-1 strict period boundaries;<br>• F-2 out-of-sample pre-registration | **IMPLEMENTED and TESTED** (synthetic only; 13 + 16 tests, both Python versions); `REPLAY_VERSION` 2 | n/a (offline) | — (reports: `JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md`, `JOHANNA_OOS_REGISTRATION_REPORT.md`) |
| 25 | Legacy collector bars labelled UTC but stored on the MetaQuotes-Demo clock (New York + 7, i.e. +3 h); the `"UTC"` label is ambiguous in code | **Investigated** (`JOHANNA_MT5_TIMESTAMP_INVESTIGATION.md`); correction and migration **PROPOSED, NOT APPROVED** | — | D9 |
| 26 | Read-only Exness export inspector (`history_exports.py`, `scripts/inspect_history_export.py`) | **IMPLEMENTED and TESTED**; v3 (2026-11-21) classifies every week from its boundary bars (year-end blind spot removed; `tests/test_history_session_weeks.py`) | n/a (offline) | — |
| 27 | Converter from inspected export to replay dataset (keeps original timestamps, hashes, provenance) | **IMPLEMENTED and TESTED** (approved 2026-11-21); converter v2 produced EURUSDc c2 | n/a (offline) | — |
| 28 | EURUSDc H1 Baseline v1 **c2** dataset (`EURUSDc_H1_baseline_v1_c2_d51acdd392a6`; 31 session weeks flagged, 6 year-end holiday weeks recorded) | **COMPLETE AND VALIDATED** (converter verification and an independent audit; c1 unchanged) | n/a (research, outside `data/`) | Your review. **`..._c2_4753e357f1b5` is void** (an intermediate produced before the final lint fix; do not use; kept untouched, for your disposal: D13) |
| 29 | Replay safeguards: symbol identity for every role, mandatory development registration, canonical registry, final out-of-sample claim, exploratory out-of-sample exclusion, extended fingerprint (identity v3) | **IMPLEMENTED and TESTED** (synthetic only; see the c2 test-results report for full-suite status) | n/a (offline) | The canonical registry directory does not exist yet (created only with D11) |
| 23 | Historical replay framework (`src/johanna/replay/`, `scripts/run_replay.py`) | **IMPLEMENTED and TESTED (synthetic only)**; 43 tests pass on both versions; full-suite criterion as for every item (browser intermittents) | n/a (offline) | Real-data use needs D4; results will be gross-only until cost evidence exists (#17) |
| 13 | TC-I3 persist TC6 evidence IDs and T4 reason codes in the journal | **BLOCKED** | — | Decision: changes production journal content (no schema change needed; JSON evidence) |
| 14 | TC-I4 stop-reference rule research (confirmed swing vs pullback extreme) | PROPOSED, NOT APPROVED (measurement implemented) | — | Needs outcome data (#12) and an explicit Phase 4 decision |
| 15 | Gating uses of any diagnostic (e.g. a T6 feasibility filter) | PROPOSED, NOT APPROVED | — | Excluded by the P6.2b.8 brief; needs your decision with evidence |
| 16 | TC-I11 higher-timeframe confirmation; TC-I12 level scoring | PROPOSED, NOT APPROVED (low priority) | — | After the baseline |
| 17 | Verified cost evidence (`COST_TERMS` empty) | BLOCKED | — | Broker evidence and your approval; until then every proposal stays UNVERIFIED (correct, fail-closed) |
| 30 | Transaction cost evidence module (research, `src/johanna/costs/`) | **IMPLEMENTED and TESTED (synthetic only); INACTIVE** (2026-11-21). No real evidence; not wired into risk, trading or replay | n/a | Your review; then separate approvals: D15 (evidence collection), D16 (any integration) |
| 18 | Shadow scheduler activation (forward evidence) | BLOCKED (your decision) | OFF | Your decision |
| 19 | Monitoring, reconciliation, notifications activation | BLOCKED (your decision) | Inactive | Your decision |
| 20 | Commit of P6.2b.9, P6.2b.10, diagnostics, documents | NOT STARTED (Git is only on request) | — | Your request |
| 21 | Stale test-browser profiles in `%TEMP%` | **COMPLETE** (authorised cleanup 2026-11-20: 21 folders deleted, 906.7 MB recovered, 0 skipped) | — | — |
| 22 | B7.3 (Market Analysis, Decisions & Risk, cost readiness) | NOT STARTED | — | Separate phase approval |

## 2. Blocked items: exact requirements

| Item | What is needed |
|---|---|
| Strategies 2–4 | Numeric definitions for every `NOT YET DEFINED` parameter in `JOHANNA_FOUR_STRATEGY_SPECIFICATION.md` §F, recorded with evidence in the research register |
| TC-I2 replay | The archive is insufficient; the framework is hardened (F-1, F-2 fixed). Needed:<br>• Exness MT5 exports, 2016 → past 2026-11-01, outside `data/` (D4a);<br>• `READY_FOR_CONVERSION` inspection reports;<br>• converter approval (D10);<br>• registration; then your separate approval to run |
| TC-I3 journal evidence | A decision that new decision records may carry the TC6 evidence ID and T4 reason codes (additive JSON; no migration) |
| Costs | Verified commission, slippage and holding assumptions per symbol (broker evidence) and your approval |
| Browser intermittents | One of the options in D1 |

## 3. Decisions you need to make before the next phase

| ID | Decision | Options |
|---|---|---|
| D1 | Windows/Edge `ERR_NO_BUFFER_SPACE` intermittents (sequential runs were tried on 2026-11-20 and did **not** remove them). **Recommended policy** (strict functional criterion; browser failures classified only with network-layer evidence plus an individual re-run, every failure and re-run recorded): `JOHANNA_DEPLOYMENT_AND_VALIDATION_REPORT.md` §9.2 | (a) approve a dedicated investigation of the Edge network-service error (e.g. Chrome or Chromium via `JOHANNA_BROWSER`, Edge network-service flags, OS socket/non-paged-pool counters); (b) accept as environmental for validation purposes, with the evidence in the P6.2b.10 and deployment reports, and define an acceptance rule (e.g. browser-only failures re-run individually and reported); (c) keep "3 consecutive clean" as a hard gate and treat the item as blocking |
| D2 | Formal acceptance of P6.2b.8, P6.2b.9 and P6.2b.10 | accept / request changes |
| D3 | Deploy the diagnostics | restart the backend yourself (Ctrl+C, then `python -m johanna` from the project directory; schema stays v6, so no migration) |
| D4 | TC-I2 replay | Archive access done (insufficient). D4c resolved (fixes implemented). Remaining:<br>• **D4a:** export Exness history for the nine combinations to a folder outside `data/` (guide §2) and supply the files for inspection;<br>• **D4b:** confirm the periods and rules (now `FROZEN_PROTOCOL`);<br>• **D4d:** costs stay unknown (default) |
| D5 | TC-I3 journal evidence | approve the additive evidence fields, or not |
| D6 | Strategy 2–4 parameters | provide or commission research for parameter values |
| D7 | Commit and push | when, and which branch |
| D8 | Shadow scheduler and monitoring activation | separately, when you choose |
| D9 | Legacy collector timestamps | Approve the label fix plus a migration to a new store root, or archive the 8 days of demo bars outside `data/` (investigation §8); or leave as is (labelled shifted, never analysed) |
| D10 | Converter (#27) | **Resolved 2026-11-21** (implemented; c1 and c2 produced) |
| D11 | EURUSDc H1 registration and replay | Separate approvals, in order: create the canonical registry directory; register the development experiment on c2; run development replay; register the out-of-sample experiment; the single out-of-sample run. **None is approved** |
| D12 | Formal acceptance of `JOHANNA_BASELINE_EVALUATION_PROTOCOL.md` | Accept as written, or request changes. Its parameters are frozen in code, but the document itself has not been formally accepted |
| D13 | Void intermediate `EURUSDc_H1_baseline_v1_c2_4753e357f1b5` | Keep as a record, or authorise its deletion (it is identical to the definitive c2 except for the embedded converter code fingerprint) |
| D14 | Reference source hash | The CSV hashes to `83f60789b3fb2b9b1ae9293d0e6f5b8834e72f74a7e933251407c6eb91114489`. Both briefs quoted `…1ae9290d3e6f…` (two characters transposed). Confirm the recomputed value |
| D15 | Cost evidence collection | Approve collecting real evidence (platform specifications, published commission/swap terms, account statements, captured quotes, manual-execution fills) into a research evidence directory outside `data/`. Nothing is collected yet |
| D16 | Cost module integration | Whether, and how, research cost estimates may feed replay net metrics, or production `COST_TERMS` / the cost-policy registry. Each is separate; none is approved |

**The week is not declared closed in this register.** That is your decision after review.
