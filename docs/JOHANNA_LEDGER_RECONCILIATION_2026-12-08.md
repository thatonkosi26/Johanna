# Johanna — Ledger reconciliation and current-phase engineering record (2026-12-08)

**Author:** Claude (implementation and technical review agent), working from `docs/CLAUDE_HANDOVER_2026-12-07.md`.
**Supersedes for open-item status:** `docs/JOHANNA_OUTSTANDING_WORK_REGISTER.md` (dated 2026-11-21, amended to 2026-12-04). That register is kept unchanged as the historical record. Where it disagrees with this document, this document reflects later recorded decisions and the current source.
**Scope of this session:**
- reconcile the ledger (R0);
- triage and repair the regression baseline (R1);
- close G9R-I1 (R2);
- reconcile the legacy items (R3);
- state every remaining gate.

No MT5 access or market data, no production journal, database or cost-term change, no provider call, no scheduler, no deployment or restart, no deletion, no Git commit or push.

## 0. Status vocabulary

Each dimension is stated separately and none implies another:
- **Implemented:** code exists in the working tree.
- **Tested:** automated tests on synthetic data pass.
- **Reviewed:** "self-reviewed" means by the implementing agent; "independently reviewed" means by a separate reviewer, with a record.
- **Accepted:** the user's recorded decision.
- **Deployed:** the running backend serves the code, after a user restart.
- **Approved for production:** a separate user approval, for example cost records, migration or activation.

**Runtime fact (read-only process listing, 2026-12-08):** the backend `python -m johanna` (PID 24932) has run since 2026-12-06 21:13 UTC. It predates every change in this document, so **nothing below is deployed**.

## 1. Reconciled ledger of open and recently changed items

| ID | Item | Evidence (source / record) | Implemented | Tested | Reviewed | Accepted | Deployed | Remaining gate / owner | Acceptance test |
|---|---|---|---|---|---|---|---|---|---|
| L1 | Phase 3 four-strategy engine (old register rows 37–38) | `JOHANNA_CURRENT_STATUS.md` DD-34 banner: **accepted by the user 2026-12-04**; `JOHANNA_PHASE3_IMPLEMENTATION.md` §6.14 | Yes | Yes | Independently (Gate9 review) | **Yes (2026-12-04)** | Unverified (the running backend started 2026-12-06 from source then present; not checked file by file) | None for acceptance. Old register row 38 ("awaiting acceptance") is **superseded** | — |
| L2 | **G9R-I1**: Phase 4 compares the analysis with the request | Gap confirmed in source and closed this session (`JOHANNA_PHASE3_IMPLEMENTATION.md` §6.15) | **Yes (2026-12-08)** | Yes (38 new tests and fixture corrections; §3) | Self-reviewed only | No | No | Independent review (optional, recommended); your acceptance; restart (D3) | `tests/test_g9r_i1_analysis_identity.py`; full regression §3 |
| L3 | R-Phase 4 (opportunity detection and ranking) | `R_PHASE_4_5_IMPLEMENTATION_REPORT.md`; handover §2 | Yes | Yes | Independent read-only review recorded | **Yes (2026-12-05)** | Unverified | Deployment (D3) | — |
| L4 | R-Phase 5 (decision intelligence) | Same | Yes | Yes | Same | **Yes (2026-12-05)** | Unverified | Journal v7 stays **staged**; production stays v6. Registration/migration needs separate approval | — |
| L5 | Phase 7 cost and risk engineering and frontend | `PHASE_7_ACCEPTANCE_MATRIX.md` (88/89 PASS, CE-6 BLOCKED); handover §3 | Yes | Yes (but see L7: the recorded RG-1/RG-2 full-suite evidence did not include the D16 wording change) | Self-review recorded | Engineering/frontend: **accepted** (as the user reported) | Unverified | — | — |
| L6 | **Phase 7 as a whole** | Matrix CE-6 BLOCKED | — | — | — | **No** | — | CE-6 / D15 real evidence (L9) and your phase decision | Acceptance matrix; this §3 |
| L7 | D16 production cost-gate pathway | `D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md` §10; handover §3 | Yes | Yes | Self-review recorded (not an independent repeat) | **Yes** (the user accepted it on their supplied self-review and test report; a pathway approval, not a cost value) | Unverified | None for the pathway. Production `COST_TERMS` stays empty | `tests/test_d15_d16_cost_gate.py` |
| L8 | D16 operator workflow (record/approve evidence) | Collector doc §9 item 7, review R4: "no operator tool"; "a small, separately authorised operator script (or dashboard flow) is needed" | No | — | — | — | — | **Decision DQ-A (§4)**: whether it is in scope. Any write path reaches the production v6 journal's registry tables | API/UI contract, auth, typed-back value, tamper, duplicate/conflict, expiry, append-only audit, temp-journal persistence |
| L9 | D15 real cost evidence (CE-6) | One market-hours session (`artifacts/mt5-cost-evidence/session-1`, 2026-12-07; 17 OBSERVED quotes per instrument); no session-2 file present | Collector: yes | Collector: yes | — | **No** | — | Your evidence: Standard Cent account-type confirmation; dated Standard Cent commission; any further capture (separately authorised MT5 use); M15 holding method/value; per-record decisions. Slippage 1.5 pips per execution is a **provisional research assumption** | Independently reviewed evidence packet; typed-back approval per record |
| L10 | M15 historical data pipeline (handover R4) | Saved 2,000-bar samples per symbol; six-request check 6/6 REPRODUCIBLE (`artifacts/mt5-cost-evidence/m15-reproducibility-check/REPORT.md`); converter refuses non-H1 (`history_conversion.py`) | No (converter/inspector not M15-complete) | — | — | — | — | D-EV-2, D-EV-3, Tracker DATA; MT5 exports separately approved. Readiness audit §3: **the converter extension itself needs its own approval** | Data contract and per-instrument readiness (handover R4) |
| L11 | M15 holding-period study and four-strategy replay (12 cells; R5) | `JOHANNA_EMPIRICAL_VALIDATION_READINESS.md` rows 20–23 (M) | No | — | — | — | — | D-EV-2/-3/-5/-11/-17/-19, D11/D12, data (L10), registration and run authority. Readiness audit §3: **the replay extension and the coordinator-fingerprint change each need approval** | Handover R5 |
| L12 | TC-I2 EURUSDc H1 c2 baseline replay (R9) | c2 dataset present in the research store (`JohannaResearch/history/converted/EURUSDc`); never registered or run | Framework yes | Synthetic | Independent audit of c2 | No | n/a | D11 stages (registry directory → dev registration → dev run → OOS registration → one OOS run) and D12 protocol acceptance. Note: `RISK_ENGINE_VERSION` moved 5 → 8 since c2 readiness, so any registration fingerprints the current engine | Registration immutability, fingerprints, one-time OOS claim |
| L13 | P6.2b.8 shared structural-target contract | Old register row 1; `JOHANNA_CURRENT_STATUS.md` §15.2 "user acceptance pending"; deployed 2026-11-20 | Yes | Yes (current suite, §3) | — | **No record found** | Yes (since 2026-11-20 and every later restart) | D2: your formal acceptance | `tests/test_structural_target_contract.py`, `test_p628_phase4_targets.py` |
| L14 | P6.2b.9 browser backlog (`request_queue_size = 64`) | Old register row 3 | Yes | Yes | — | **No record found** | Yes | D2 | `tests/test_browser_harness_network.py` |
| L15 | P6.2b.10 clock-deterministic risk tests | Old register row 4: COMPLETE AND VALIDATED (test-only) | Yes | Yes | — | **No record found** (D2 lists it) | Test-only | D2 | — |
| L16 | B7.2 frontend shell | Old register row 2; `B72_IMPLEMENTATION_REPORT.md` | Yes | Yes (§3) | — | **No record found** | Yes | D2. The report's two literal placeholders (`__TESTS__`, `__RACE__`) are **filled this session** with dated current evidence; the original run results were never recorded | `tests/test_browser_b72.py` |
| L17 | Browser `ERR_NO_BUFFER_SPACE` / WebSocket-reset intermittents (D1) | Old register row 5; handover §7 (237 errors on 2026-12-07) | — | See §3: **not reproduced** in this session's runs | — | — | — | **D1** acceptance rule (§4). Not permanently resolved | §3 |
| L18 | Four-strategy parameters (BR/RR/LS provisional; RQ-LS-3; TC-I4/I11/I12) | Old register rows 9–11, 14–16; K8 | Source | Synthetic | — | Provisional (`PROVISIONAL_UNVALIDATED`, K8) | Partly | D6; registered empirical research | Handover R10 |
| L19 | H4 Option B informational context | Old register row 36: approved **as a future direction**, not implemented | No | — | — | — | — | A scoped implementation authorisation | Handover R11 |
| L20 | Legacy timestamps D9; void c2 intermediate D13; source hash D14; commit/push D7 | Old register §3 | — | — | — | — | — | Each is your separate decision | — |
| L21 | B7.3; shadow scheduler; monitoring/reconciliation/notifications | Old register rows 18, 19, 22 | B7.3 not started; others inactive | — | — | — | OFF/inactive | Phase-scope decision; D8 activation | Handover R13 |
| L22 | Phase 6 ML / Gemini | Handover §2; no implementation; inert placeholder; flag false | No | — | — | — | — | Roadmap sequencing, provider, privacy and budget decisions; no call authorised | Handover R14 |
| L23 | TC-I3 journal evidence; trend diagnostics | Old register rows 7, 13: "needs a restart" | Yes | Yes | — | TC-I3 decided 2026-11-26 | **Probably deployed** by the 2026-12-06 restart (not verified file by file) | None beyond verification | — |

**Superseded or contradictory statements resolved:**
- **Old register row 38 / Phase 3 "awaiting acceptance".** Superseded by DD-34: Phase 3 is accepted.
- **Phase 7 report / D15–D16 doc "D16 PENDING".** Superseded by the later user decision recorded in the handover: D16 is accepted as a pathway. D15 stays pending.
- **Phase 7 acceptance matrix RG-1/RG-2** ("6,053 passed, 0 failed on both Pythons"). The committed tree fails 17 `test_trend_integration.py` cases (§2, R1-b), because the D16 coordinator wording was not mapped in that test. The RG-1/RG-2 evidence therefore predates the final D16 wording. This is a records inconsistency, not a product defect. The current-tree regression is in §3.
- **Old register rows 7/13 "needs a restart".** Probably superseded by the 2026-12-06 restart (inference from process start time; not verified).

## 2. R1: regression baseline triage

Starting point (handover §7, 2026-12-07):
- Python 3.11.8: 5,991 passed, 18 failed, 237 errors, 1 skipped.
- Python 3.13.3: collection blocked (NumPy missing).

| # | Symptom | Classification | Root cause | Repair |
|---|---|---|---|---|
| R1-a | 3.13 collection import error; would also break CI (Ubuntu, `pip install -e ".[dev]"`, no MT5 extra) | **Missing declared dependency** | The new (untracked) `tests/test_diagnose_m15_history_availability.py` builds NumPy structured arrays: the real MetaTrader5 return type. NumPy was present in `.venv311` only because the `mt5` extra pulls it in | `numpy>=1.26` added to the `dev` extra (`pyproject.toml`, with a comment). Installed into `.venv` (3.13.3; NumPy 2.5.5). `.venv311` already had NumPy 2.4.6. No test skipped or weakened |
| R1-b | 17 `test_trend_integration.py::test_other_strategies_and_coordination_are_unaffected[*]` | **Test defect** (declared product change not mapped) | D16 changed the coordinator's presentation-only cost note (`restrictions.costs` and the authorising final reason) to name the user-approved cost-policy registry. The test's declared v2→v1 mapping undid only `coordination_version` and `evaluation_integrity` | `coordination_as_v1` also maps the exact D16 note back to the baseline wording, checking first that the restriction carries exactly the D16 note. The byte-for-byte digest comparison is unchanged. All 17 digests now match, which shows the wording was the only difference |
| R1-c | 1 browser chart-preference failure and 237 errors (WebSocket resets; journal, keep-alive and recency errors) on 2026-12-07 | **Environmental (not reproduced)** | See §3. Every browser module passed in this session's runs. No product or test change was made for them | None. D1 remains your decision |

## 3. Regression and quality evidence (this session)

### 3.1 Gate A — R1/R2 tree (before the DQ-A, D1 and D6 work), 2026-12-08

| Run | Tree | Result | Duration |
|---|---|---|---|
| Baseline, Python 3.11.8 | Original committed tree plus the untracked files present at session start (collected before any edit) | **17 failed, 6,229 passed, 1 skipped, 0 errors** (exit 1). The 17 failures are exactly R1-b | 38 min 41 s |
| Intermediate, Python 3.13.3 | R1 and G9R-I1, before the last two fixture corrections | 2 failed (`test_p6_corrective.py`, analysis/request pairing; corrected, §6.15 of the Phase 3 document), 6,282 passed, 1 skipped | 36 min 47 s |
| **Final, Python 3.13.3** | Tree fingerprint `ce2e4d2b…` | **6,284 passed, 1 skipped, 0 failed, 0 errors (exit 0)** | 34 min 30 s |
| **Final, Python 3.11.8** | Same tree, `ce2e4d2b…` | **6,284 passed, 1 skipped, 0 failed, 0 errors (exit 0)** | 35 min 36 s |

**Tree fingerprint:** SHA-256 over the sorted per-file SHA-256 of every `.py`, `.js`, `.html`, `.css`, `.json` and `.toml` file under `src/`, `tests/` and `scripts/`, plus `pyproject.toml`. It was identical before and after both final runs. The two final runs ran concurrently.

**Skip:** the single skip is the POSIX `chmod` test (`tests/test_journal_store.py:107`), which does not apply on Windows.

**Browser tests:** all 249 passed in every run above. No `ERR_NO_BUFFER_SPACE`, WebSocket reset, journal, keep-alive or recency error occurred. The 2026-12-07 errors (237) are therefore **not reproduced**. Under the D1 policy (§6) they cannot be classified as environmental, because no network-layer evidence was recorded for them; they remain unexplained historical failures.

**Ruff (both venvs, ruff 0.17.2):**
- `ruff check .`: all checks passed.
- `ruff format --check .`: 395 files already formatted.

**Frontend:** `node --check` (Node v23.9.0) passed for `app.js` and all 28 modules. No `package.json` or JavaScript unit runner exists; the frontend is exercised by the browser suites above.

### 3.2 Gate B — final tree (DQ-A, D1, D2b fixes, D6/M15 docs), 2026-12-08/09

| Check | Result |
|---|---|
| Tree fingerprint of the full runs (`src`, `tests`, `scripts`, `pyproject.toml`) | `afa1153c4486176f96e057528ed7875eea59bb7c9a4c58d4597a0f4459138076`; identical before and after both runs |
| Full suite, Python 3.13.3 | **6,431 passed, 1 skipped** (POSIX chmod), exit 0, 41 min 05 s |
| Full suite, Python 3.11.8 | **1 failed, 6,430 passed, 1 skipped**, exit 1, 33 min 37 s |
| The 3.11 failure under the D1 policy | `test_browser_smoke.py::test_zoom_keeps_the_candle_under_the_cursor`: page never rendered ("Timed out waiting for #signin-form"). Structured evidence recorded in the test's own window: `net::ERR_NO_BUFFER_SPACE` on `/assets/modules/overlay.js`, 0.141 s after navigation. Individual re-run on 3.11.8 (2026-12-09 06:31 UTC): **passed**, proven by JUnit (1 test case). Classification: **ENVIRONMENTAL** (does not count as a failure). Records: `failures-final-311.jsonl`, `classifications.jsonl`, `REPORT.md` in the run's failure directory (session scratchpad) |
| Ruff check / format | All checks passed; 403 files already formatted |
| `node --check` (app.js and every module, including `cost_workbench.js`) | All pass |

**An earlier, aborted attempt is kept for the record.**
- Its 3.13 run reached about 20% with one genuine failure: `test_starting_twice_adds_no_timers_or_listeners_and_stop_ends_polling`. The workbench registered a second window `pagehide` listener on every page load.
- **Fix:** the listener now exists only while a workbench session is open. The test's assertion is unchanged, and a browser test checks the add and the removal.
- That run was stopped because its tree was stale, and both runs were restarted on the fixed tree.

**Change after the full runs.** The classifier crashed on a relative `--python` path before writing anything. The fix resolves the interpreter path, with a new test. Only `scripts/classify_browser_failures.py` and `tests/test_browser_failure_policy.py` changed; no product code.
- That test file passes on both interpreters: 22 passed on 3.13.3 and 22 passed on 3.11.8.
- The current tree fingerprint is `b77d13418993315cb5ace3f18bdc0f342edb81bdab9ac8fac682cb73f5365295`.
- The full suites were **not** re-run on this exact tree.

## 4. Decisions (updated after the 2026-12-08 approved-decisions directive)

| ID | Decision as approved | Implementation state (this record) |
|---|---|---|
| DQ-A | **(a)**: API and frontend workflow on temporary journals only; production writes disabled in code | Implemented (§6). Independent review: §11. Not formally accepted |
| D1 | Environmental only with network-layer evidence, an individual re-run, and both recorded | Implemented (§7). Not formally accepted |
| D2 | Reconcile P6.2b.8, P6.2b.9, P6.2b.10 and B7.2 individually; fix genuine defects; do not invent acceptance | Reconciled (§8). No acceptance recorded |
| D2b | Independent review of G9R-I1; fix defects; do not mark accepted | Reviewed, findings fixed (§9). **Not accepted** |
| D3 | No restarts | None made. The running backend (PID 24932) was not touched |
| D6 | Research and preparation only for BR1/RR3/LS1 parameters | `JOHANNA_D6_STRATEGY_PARAMETER_RESEARCH_PLAN.md`; no value changed |
| D7 | No commits or pushes | None made |
| D8 | Stays disabled | Unchanged |
| D14 | Investigate and present source-hash evidence; no confirmation asserted | §10 |
| D15 | Outstanding; `COST_TERMS` empty; gate fail-closed; 1.5-pip slippage provisional | Unchanged. The workbench cannot reach production (§6) |
| H4 Option B | Future only | Not started |
| B7.3 | Deferred | Not started |
| Phase 6 | Deferred until Phase 7 is accepted | Not started |
| M15 (D-EV-2/-3/-5/-11/-17/-19, D11/D12) | Documentation and offline designs only | `JOHANNA_M15_OFFLINE_DESIGN_2026-12-08.md`; no export, replay or holding rule |

> **Later decisions (2026-12-09).** The owner's roadmap decisions RD-0 to RD-9 are recorded in `JOHANNA_ROADMAP.md` §23. Decisions RD-10 to RD-16 followed on the same day. They amend DD-05 (RD-2: building scheduled M15 cycles authorised, activation not; RD-12: activation locked in the backend), approve in principle the contract-change proposal for per-instrument decision isolation, with owner decisions RD-10.1 to RD-10.3 resolved (RD-10; implementation deferred), and defer MP-1 to MP-4 until after the Phase 7 reviews (RD-16). They do not change any row above, and no Phase 7 item is accepted by them.

## 5. Next-phase readiness

Assessed in §12 after the final regression evidence.

## 6. DQ-A — cost-evidence workbench (temporary journals only)

**Files:**
- `src/johanna/cost_workbench.py` (new);
- wiring in `application.py` and routes in `api.py` (`/api/costs/workbench…`);
- `web/modules/cost_workbench.js` (new), an Evidence-page section, and CSS;
- tests: `tests/test_cost_workbench.py` (117 as of 2026-12-09) and `tests/test_browser_cost_workbench.py` (7, real browser).

**The boundary is enforced in code:**
- `PRODUCTION_WRITES_ENABLED = False`.
- Each session journal is created under a `johanna-cost-workbench-*` directory in the system temp directory.
- `assert_temporary` refuses:
  - anything outside the temp directory or the workbench root;
  - the project `data/` directory (case-insensitive, links resolved);
  - the application's own data directory.
- It is re-checked before every write, and the store's `data_dir` must equal the session directory.
- The workbench is never given the production `journal_store`, `cost_registry` or `cost_gate`.
- A test drives a full approval through `JohannaApplication` and proves the production registry, gate and audit log are unchanged. Every browser test ends with the same proof.

**Authorisation and validation:**
- Writes need the per-session token (`X-Johanna-Workbench-Token`). Only its SHA-256 is stored and it is compared in constant time.
- Starting a session needs the body `{"mode": "temporary"}` exactly.
- The existing loopback Host/Origin and JSON body protections apply.
- Evidence is always recorded PROVISIONAL; holdings PROPOSED and for H1/H4/D1 only.
- Unknown fields, future evidence dates and non-Standard-Cent accounts are refused.

**Decisions:**
- Only APPROVED or REJECTED, always with a reason.
- Approval needs the converted value typed back. The page shows the conversion steps and a masked format and never pre-fills the value.
- Pips slippage with unknown or unsupported quote digits is unconvertible, and approval fails closed instead of using the registry's 5-digit default. This defect was found and fixed during this work.
- Approval also needs current, matching reference terms for every covered instrument: the same broker-terms fingerprint and, for commission, a lot size equal to the contract size. Otherwise it is refused with `terms_mismatch`. A future effective date does not refuse approval, but the record stays excluded (NOT_YET_EFFECTIVE). This was added after review finding WB-1.
- Closed or superseded records refuse further decisions.
- All checks and the write run under the session lock (WB-3).

**Review:**
- Per-instrument assessments are shown: VERIFIED, BROKER_TERMS_CHANGED, LOT_SIZE_MISMATCH, NOT_YET_EFFECTIVE, EXPIRED and so on.
- Exclusion reasons are shown: NOT_APPROVED, REJECTED, SUPERSEDED, EXPIRED, UNCONVERTIBLE, SYNTHETIC_EVIDENCE, BROKER_TERMS_MISSING, and per instrument BROKER_TERMS_UNKNOWN, BROKER_TERMS_CHANGED, LOT_SIZE_MISMATCH and NOT_YET_EFFECTIVE. Every problem is listed, not only the first assessment status.
- A gate simulation is labelled "applies to production: NO". It also lists any approved record that the current reference terms make unusable (`reference_terms_warnings`).
- The audit log is append-only (SQL triggers), with hash-chain verification and tamper detection tested.

**Token:** it is held in browser module memory only. A browser test proves it is not in storage, the URL, cookies or the DOM.

**Session lifecycle:**
- "End session" (`POST …/{session}/close`, token required, empty body) stops the journal, deletes its directory and frees the slot (WB-2). The page also sends it when it closes.
- Sessions are capped at 8 per backend run and 500 records each (WB-4).
- An identical record returns 200 with `duplicate: true`, not 201 (WB-7).

There is no automatic promotion: nothing in the workbench writes `COST_TERMS`, the production registry or a risk proposal.

## 7. D1 — browser-failure policy

**Files:**
- `tests/browser_failure_policy.py` (new);
- the hook imported in `tests/conftest.py`;
- `tests/browser_harness.py` (`live_browsers()` weak registry);
- `scripts/classify_browser_failures.py` (new);
- `tests/test_browser_failure_policy.py` (33 tests as of 2026-12-09, including subprocess end-to-end runs covering every class, each review finding, and raw-count reconciliation).

**Evidence (policy v2, after review findings D1-1 and D1-4):** structured records only, never failure text, and only those observed inside the failing test's own window (from its setup). Two kinds qualify:
- Chromium `Network.loadingFailed` errors that name a resource condition (`ERR_NO_BUFFER_SPACE`, `ERR_INSUFFICIENT_RESOURCES` and similar). Refused, reset, closed and empty responses never qualify.
- Resource exhaustion (WSAENOBUFS/ENOBUFS) on the harness's own DevTools socket, recorded where the harness catches it. Resets of that socket are recorded as context only.

A test without a recorded start gets no evidence (fail closed).

**Recording:** a failed `browser`-marked test (setup, call or teardown) appends one JSON record to `logs/browser-failures/failures-<run>.jsonl` (git-ignored; override `JOHANNA_BROWSER_FAILURE_DIR`). The record holds:
- the failure text;
- the network failures of the live harness browsers;
- the extracted environmental evidence;
- a TCP-state summary.

The hook returns the report unchanged. There is no retry, no reclassification and no change to the exit status, and a passing run writes nothing.

**Classification:** `classify_browser_failures.py --rerun` runs each recorded test once on its own. A pass must be **proven** from a JUnit XML report: exactly one executed test case with no failure, error or skip (finding D1-2). A skip, xfail, deselection or collection error is an invalid re-run, and an invalid re-run gives its own reason (D1-3). The script appends the result to `classifications.jsonl` (append-only), with a Markdown report. The classes are:
- **ENVIRONMENTAL** only with recorded network-layer evidence **and** a passing individual re-run;
- **REPRODUCED** when the re-run fails;
- **UNEXPLAINED_NOT_REPRODUCED** when the re-run passes without evidence (still a failure);
- **PENDING_RERUN** when no re-run exists or the re-run was invalid.

Exit status: 0 only when nothing still counts as a failure.

**Regression reporting rule (from this record on):** a full run with browser failures is reported with its classification report attached. Only ENVIRONMENTAL failures may be excluded from the failure count, and the exclusion is stated with its evidence.

## 8. D2 — individual reconciliation

| Item | Own verdict (report) | Verified now | Genuine defect found | Acceptance |
|---|---|---|---|---|
| P6.2b.8 (structural-target contract) | PARTIAL: implementation complete; failures were browser intermittents | `analysis/targets.py`; `risk_engine.py` revalidates via `validate_structural_target`; target, TC6 and risk tests pass in both 2026-12-08 full runs | None. The snapshot race was fixed test-only in the P6.2b.8 follow-up | **None recorded** |
| P6.2b.9 (server backlog) | PARTIAL: backlog 64 fixed refusals; `ERR_NO_BUFFER_SPACE` remained | `__main__.py` `request_queue_size = 64`; `tests/test_server_backlog.py` passes | None. The remaining client-side condition is handled by D1 classification, not by code | **None recorded** |
| P6.2b.10 (socket and clock tests) | PARTIAL: clock tests deterministic; `ERR_NO_BUFFER_SPACE` unresolved | The 7 clock-dependent tests pass in both full runs | None | **None recorded** |
| B7.2 (application shell) | Report had unfilled placeholders `__SUMMARY__`, `__TESTS__`, `__RACE__` | Placeholders now hold dated 2026-12-08 evidence, each marked as never originally recorded; B7.2 browser tests pass (71 in the targeted rerun) | None | **None recorded** |

**Regression coverage per item (verified to exist and pass on 2026-12-09):**

| Item | Tests guarding its requirement |
|---|---|
| P6.2b.8 | `tests/test_structural_target_contract.py`, `tests/test_p628_phase4_targets.py` (every instrument and timeframe; malformed evidence REJECTED) |
| P6.2b.9 | `tests/test_server_backlog.py::test_a_connection_burst_is_queued_not_refused_and_then_served` (real `listen()` backlog) |
| P6.2b.10 | The seven clock-dependent cost and risk tests named in the P6.2b.10 report (deterministic across simulated instants) |
| B7.2 | `tests/test_browser_b72.py`, `tests/test_b72_assets.py`, `tests/test_browser_overlay.py:318` (snapshot race) |

The remaining `ERR_NO_BUFFER_SPACE` condition (P6.2b.9/.10) is not an application defect. Under D1 it is handled by evidence-based classification, never by retries.

The criterion in all three P6.2b reports was three consecutive clean full runs per interpreter (C-18 style). It was never met at the time. The 2026-12-08 evidence is two clean runs (one per interpreter) on one tree. That is evidence for your decision, not acceptance.

## 9. D2b — G9R-I1 independent review

**Reviewer verdict:** B (minor findings only). No false refusal on any production path; no bypass; 715 targeted tests passed on both interpreters.

| Finding | Action |
|---|---|
| F1: a refused result still carried the foreign analysis's setup evidence | **Fixed:** `_setup` drops `setup` on an identity refusal; test asserts it |
| F2: `analysis_identity` falls back to the INPUT_UNAVAILABLE category | Kept, consistent with `analysis_timeframe`; documented |
| F3: snapshot id, suite labels, broker symbol and HTF context are not identity-checked (none decides anything) | **2026-12-09:** snapshot id and broker symbol are now checked for consistency (§13.2); suite labels and HTF context remain a recorded limitation |
| F4: mutation coverage symbol-only | **Fixed:** timeframe-only mutation, an assess-path mutation for all four strategies, and exact-comparison cases (whitespace and case) added; 43 tests pass |
| F5: the unrelated D16 cost-note mapping is in the same diff | Recorded. It belongs to R1-b, not G9R-I1 |
| F6: `RISK_ENGINE_VERSION` left at 8 | **Resolved 2026-12-09: bumped to 9** under the closure directive (§13.1) |

After the fixes, 641 tests in the risk, Phase 4, trend-integration, shadow and opportunity suites pass. G9R-I1 is **not accepted**.

## 10. D14 — source-hash evidence (no confirmation asserted)

| Item | Value |
|---|---|
| File hashed (read-only) | `EURUSDc_H1_201601030000_202611202100.csv` at the repository root: 3,704,936 bytes, modified 2026-11-21 00:40 (local), 60,910 lines; first bar 2016.01.03 00:00, last bar 2026.11.20 21:00 |
| SHA-256 computed 2026-12-08 | `83f60789b3fb2b9b1ae9293d0e6f5b8834e72f74a7e933251407c6eb91114489` |
| Recorded in project docs | Identical: `JOHANNA_EXNESS_EURUSDC_H1_SAMPLE_INSPECTION.md`, the readiness document and the register |
| Brief's value | `…1ae9290d3e6f…`: differs from the computed value at hex positions 23 and 25 (1-based), where `3` and `0` are swapped (`…9293d0…` vs `…9290d3…`). Corrected 2026-12-09; the 2026-12-08 text wrongly said "adjacent" |
| Re-verification 2026-12-09 | Same file, same size (3,704,936 bytes) and mtime. SHA-256 recomputed with three independent implementations, all `83f60789…4489`: GNU `sha256sum`, Python `hashlib` (isolated mode, 1 MiB chunks) and Windows `certutil -hashfile SHA256` |

**Limits:**
- The file hashed is the copy at the repository root. Whether it is byte-identical to the copy the research store's c2 conversion read was not checked here, because the research store was not opened.
- Confirming the reference hash is your data-governance decision.

## 11. Independent review of DQ-A and D1

**Reviewer verdict:** C (defects requiring fixes). The reviewer found no production-write path. On both interpreters, 157 targeted tests passed before the fixes.

| ID | Sev | Finding | Action |
|---|---|---|---|
| D1-1 | high | Evidence matched as substrings of the failure text: an application assertion naming `ConnectionResetError` plus a passing re-run became ENVIRONMENTAL (reproduced) | **Fixed:** structured, windowed evidence only; resets no longer qualify; regression test in the end-to-end run |
| D1-2 | high | A skipped re-run (exit 0) counted as a pass (reproduced) | **Fixed:** JUnit-proven single-test pass; regression test |
| D1-3 | low | An invalid executed re-run was described as "not recorded" | **Fixed:** its own rationale |
| D1-4 | low | Module-scoped browsers carried earlier tests' network failures | **Fixed:** evidence window from the test's setup; test |
| WB-1 | medium | Mismatched fingerprint, lot size or effective date could be approved; afterwards exclusions were empty and the gate simulation looked clean | **Fixed:** approval refused on mismatched or unknown terms; all problems listed as exclusions; gate-simulation warnings; tests (backend and browser) |
| WB-2 | low | No way to end a session: 8 reloads exhausted the limit | **Fixed:** token-authorised close (API, UI button, page-hide); tests |
| WB-3 | low | State checks ran outside the session lock | **Fixed** |
| WB-4 | low | No record cap | **Fixed:** 500 per session; test |
| WB-5 | info | One unescaped (server-validated) value | **Fixed** |
| WB-6 | info | `assert` used as a runtime check | **Fixed:** explicit check |
| WB-7 | info | Duplicate returned 201 | **Fixed:** 200; test |

**Not verified by the reviewer:**
- behaviour under genuinely induced network faults;
- Windows ACLs and junction planting by another local user.

The fixes were not re-reviewed by a separate reviewer.

## 13. Phase 7 closure cycle (2026-12-09)

### 13.1 F6 — `RISK_ENGINE_VERSION` 8 → 9

**Decision: bump.** Evidence:
- Inputs refused under v9 were constructible and approvable under v8, as the mutation tests prove.
- The refused result's shape changed (`setup` withheld).
- Precedent: v6 (D-1) and v7 (H-1) were bumped for a new class of refusal. The "Gate8/Gate9 without a bump" precedent cannot be established from history.

**Consequences:**
- Shadow `dedup_key` gains `|r9`. Scheduling resumes after the latest recorded close regardless of version, so no r8 window is re-created or re-evaluated. Test: `test_a_risk_version_change_never_re_creates_recorded_windows`.
- A window still PENDING at the restart is evaluated once by v9 but keeps its immutable r8 key and column; its assessment records version 9.
- The replay configuration fingerprint changes, but no registration exists.
- The journal CHECK is satisfied; no migration.

**Updated:** `risk_engine.py` (history comment); version pins in `test_p62a_risk.py`, `test_p7_api_persistence.py` and `test_p7_risk_intelligence.py`; `JOHANNA_PHASE3_IMPLEMENTATION.md` §6.15.

### 13.2 G9R-I1 — further hardening

| Change | Tests |
|---|---|
| F3: envelope `snapshot.snapshot_id` must equal the T6 `inputs.snapshot_id`, and the T6 `broker_symbol` must equal the instrument's (when both are present) | 4 new tests; fixture `risk_fixtures.envelope(symbol=…)` now relabels `broker_symbol` (a fixture defect the check exposed) |
| Final-review G9R-1: setup evidence is withheld for an inconsistent analysis on **every** refusal path (also stale or timeframe-refused), via the pure `_identity_findings` | Stale-foreign and stale-own tests; the mutation tests now remove both parts of the check |

Total in `test_g9r_i1_analysis_identity.py`: 49 collected tests. The 3,163-test risk/shadow/decision suite passed after the F3 change.

### 13.3 Final independent review (G9R-I1 F3/F6, DQ-A fixes, D1 v2)

**Reviewer verdict:** C. One medium finding; the rest minor.
- The reviewer confirmed: the version bump and every version consumer; no false F3 refusals on production paths; workbench lock ordering, close-versus-write safety, no production write path and XSS escaping; the D1 core rules.
- Targeted suites passed: 322 on 3.13.3 and 327 on 3.11.8.

| ID | Sev | Finding | Action |
|---|---|---|---|
| D1-R1 | medium | `--pytest-log` without `--run-id` let another run's ENVIRONMENTAL verdict excuse this run's failure (reproduced: exit 0) | **Fixed:** `--pytest-log` requires `--run-id`; regression test |
| G9R-1 | minor | A stale (or timeframe-refused) foreign analysis kept the foreign setup evidence | **Fixed** (§13.2) |
| WB-1 | minor | `review` raced `close` (500s; leftover temp directories on Windows) | **Fixed:** review under the session lock with `_check`; `JournalError` → 503; close retries removal and reports `directory_removed` |
| WB-2 | minor | Page stuck on a dead session | **Fixed:** `unknown_session` drops the session and the listener; browser test |
| WB-3 | minor | A "Production" chip on unapproved records blurred the provisional/production line | **Fixed:** "non-synthetic source" / "synthetic — never production" |
| WB-4 | minor | Unbounded re-approvals | **Fixed:** 20 decisions per record; test |
| D1-2 | minor | `resolve()` would drop a POSIX venv | **Fixed:** `absolute()` |
| D1-3 | minor | An interrupted run's summary was accepted | **Fixed:** `!!!`/`Interrupted:`/`exit≠0,1` fail closed; tests. (The bare `KeyboardInterrupt` term was removed on 2026-12-09 as D1-5, §13.4) |
| R9-1 | info | A PENDING window at the restart keeps its r8 key | Documented (§13.1); the columns are immutable by design |

The fixes in this table were verified by the targeted tests and the full runs (§13.4). They were not re-reviewed by a separate reviewer.

### 13.4 Regression (reduced to one full run per interpreter at the user's direction)

**Confidence target reduced.** The directive asked for three consecutive clean full runs per interpreter. On 2026-12-09 the user directed one full run per interpreter instead, because six runs took too long. **This is weaker evidence than the original target and is not equivalent to it.** The four remaining runs were never started: the batch was stopped at the instant the third run began, and its empty log is kept as `closure-313-run2.ABORTED-by-user-direction.txt`.

**Tree:** every full run used `587bffb0…` (verified before and after). Command: `-m pytest -p no:cacheprovider -q -rfEs` with `JOHANNA_BROWSER_FAILURE_DIR` and `JOHANNA_BROWSER_RUN_ID` set.

| Run ID | Interpreter | Raw result | Duration | Exit | Classifier | Status |
|---|---|---|---|---|---|---|
| `closure-313-run1` | 3.13.3 | **6,453 passed, 1 skipped**, 0 failed, 0 errors | 25 min 35 s | 0 | exit 0; 0 recorded, 0 excluded | **Clean** |
| `closure-311-run1` | 3.11.8 | 44 failed, 6,211 passed, 1 skipped, 198 errors | 27 min 47 s | 1 | exit 1; 1 excluded, 241 still counting | **Invalid: disk full** |
| `closure-311-rerun1` | 3.11.8 | **6,453 passed, 1 skipped**, 0 failed, 0 errors | 25 min 55 s | 0 | exit 0; 0 recorded, 0 excluded | **Clean** |

The one skip in every run is `tests/test_journal_store.py:107` (POSIX `chmod`, not applicable on Windows).

**The invalid 3.11 run (`closure-311-run1`):**
- From about 81% of the run, drive C: reached 0 MB free. 189 of the errors read `OSError: could not create numbered dir with prefix … in …\pytest-1761 after 10 tries`. The other failures in that stretch are the same condition (pytest's temporary directories could not be created).
- A full disk is **not** an agreed D1 environmental class, so none of these is excluded. The run is recorded as failed and invalid, not explained away.
- Separately, at about 8%, `tests/test_browser_smoke.py::test_clock_check_reflects_a_lost_connection` failed with recorded `net::ERR_NO_BUFFER_SPACE` (loading `control.js`). Its individual 3.11 rerun passed under JUnit, so the classifier lists it as ENVIRONMENTAL. It did not recur in the rerun.
- The user freed space (11.5 GB free), and the run was repeated once on the same tree. The repetition was necessary because the invalid run left the one-run-per-interpreter requirement unmet.

**Classifier defect found and fixed (D1-5).** The first report for the invalid run said "the run was interrupted or aborted". The run had in fact completed. The pattern matched the bare word `KeyboardInterrupt` inside a printed traceback (pytest's `reraise` tuple). The error was in the fail-closed direction, but the wording was wrong.
- **Fix:** `scripts/classify_browser_failures.py` now recognises only pytest's own line-start markers: the `!!!` banner, `Interrupted:` and an exit code other than 0 or 1.
- **Test:** `test_a_traceback_mentioning_keyboardinterrupt_is_not_an_interruption`. The existing interruption tests still pass.
- **Report:** regenerated (the pre-fix report is kept as `REPORT-closure-311-run1.pre-fix.md`).

**Classification reports (complete; generated with the interpreter of each run):**

`closure-313-run1` (`.venv/Scripts/python.exe`):
```
## Raw pytest result (unchanged)
`6453 passed, 1 skipped in 1535.20s (0:25:35)`
- raw counts: {"passed": 6453, "skipped": 1}
- failed/errored test ids in the log: 0
- excluded as ENVIRONMENTAL (evidence below): 0
- still counting as failures: 0
```

`closure-311-rerun1` (`.venv311/Scripts/python.exe`):
```
## Raw pytest result (unchanged)
`6453 passed, 1 skipped in 1555.63s (0:25:55)`
- raw counts: {"passed": 6453, "skipped": 1}
- failed/errored test ids in the log: 0
- excluded as ENVIRONMENTAL (evidence below): 0
- still counting as failures: 0
```

`closure-311-run1` (`.venv311/Scripts/python.exe`, after the D1-5 fix):
```
Recorded failures: 1 · still counting as failures: 0
## Raw pytest result (unchanged)
`44 failed, 6211 passed, 1 skipped, 198 errors in 1667.50s (0:27:47)`
- raw counts: {"errors": 198, "failed": 44, "passed": 6211, "skipped": 1}
- failed/errored test ids in the log: 238
- excluded as ENVIRONMENTAL (evidence below): 1
  - tests/test_browser_smoke.py::test_clock_check_reflects_a_lost_connection
- still counting as failures: 241   (all the disk-full OSError failures; listed in full in the report)
| tests/test_browser_smoke.py::test_clock_check_reflects_a_lost_connection | call | ENVIRONMENTAL | no |
  net::ERR_NO_BUFFER_SPACE | passed (exit 0) | recorded network-layer evidence and the individual re-run passed |
```
"Recorded failures … still counting 0" covers only browser failures recorded by the policy; the raw section counts every failure in the log.

The full reports and logs were first written to the session scratchpad. On 2026-12-09 they were copied unchanged (verified with `diff -rq`) to `docs/evidence/phase7-closure-2026-12-09/run-587bffb0-closure/`.

### 13.5 Changes after the full runs (tree `1669a1dd…`)

Made after the full runs and **not covered by them**; covered by targeted runs on both interpreters:

| Change | Files | Targeted evidence |
|---|---|---|
| D1-5 classifier fix | `scripts/classify_browser_failures.py`, `tests/test_browser_failure_policy.py` (34 tests) | 56 passed on 3.13.3 and on 3.11.8 (with the swap tests) |
| D15 swap regression tests (user-requested after the swap investigation): transcribed Exness Standard Cent specifications as a labelled synthetic fixture. Covers:<br>• exact EURUSDc/GBPUSDc values in USC;<br>• the USDJPYc short at bid 161.272 (−9.177043 USC);<br>• zero-rate directions needing no holding period, and negative ones staying UNVERIFIED without one;<br>• the 0.01-lot scaling;<br>• the Wednesday triple, including the UK/US daylight-saving gap and both US transitions | `tests/test_d15_exness_cent_swap.py` (22 tests); no source change | 22/22 on both. Related cost, risk and account suites (14 files): **705 passed** on 3.13.3 and on 3.11.8 |

Ruff `check` and `format --check` clean (405 files). No production `COST_TERMS`, no default holding period, no source change to the engine.

These changes were later covered by the final full runs (§13.6).

### 13.6 Final full runs on the current tree (`1669a1dd…`, 2026-12-09)

One complete run per interpreter on the current tree, at the user's direction. The three-run target was not restored. No source, test or configuration file changed during or between the runs.

**Command:** `<python> -m pytest -p no:cacheprovider -q -rfEs --junitxml=…`, with `JOHANNA_BROWSER_FAILURE_DIR` and `JOHANNA_BROWSER_RUN_ID` set for the D1 policy.

**Tree fingerprint:** `1669a1ddfb8768659be06358d9211afb2edef5e4af55d035b7c1a2c9f8549002`. Identical before the runs, after the runs, and when re-computed after classification. Method: sha256 over the sorted file hashes of `src`, `tests`, `scripts` and `pyproject.toml` (`.py .js .html .css .json .toml`, excluding `__pycache__`).

| Run | Interpreter | Start → end (SAST) | Raw result | Exit | Skip |
|---|---|---|---|---|---|
| `final1669-313` | 3.13.3 (`.venv`) | 10:53:55 → 11:20:46 | **6,476 passed, 1 skipped** in 1607.44 s (26:47) | 0 | `tests/test_journal_store.py:107`: POSIX chmod |
| `final1669-311` | 3.11.8 (`.venv311`) | 11:20:46 → 11:48:41 | **6,476 passed, 1 skipped** in 1671.00 s (27:51) | 0 | the same |

**Inclusion check (from each run's JUnit XML):**
- 6,477 test cases (6,476 passed, 1 skipped).
- `tests/test_d15_exness_cent_swap.py`: 22 cases, all passed.
- `test_a_traceback_mentioning_keyboardinterrupt_is_not_an_interruption` (the D1-5 test): passed.
- `tests/test_browser_failure_policy.py`: 34 cases, all passed.
- The +23 over the closure runs (6,453) is exactly the 22 swap tests plus the D1-5 test.

**D1 classification** (each run with its own interpreter, `--rerun`, `--pytest-log`):
- Both runs: 0 browser failures recorded, 0 failed or errored test ids in the log, 0 excluded as ENVIRONMENTAL, 0 still counting as failures.
- Classifier exit 0 for both.

**Static checks on the same tree:**
- Ruff `check`: all checks passed.
- Ruff `format --check`: 406 files already formatted.
- `node --check` on every web module: 0 failures.

**Evidence:** `docs/evidence/phase7-closure-2026-12-09/run-1669a1dd-final/`, copied unchanged from the scratchpad and verified with `diff -rq`. It contains:
- logs, summaries, meta (timings) and JUnit XML;
- `tree_before.txt` and `tree_after.txt`;
- the run script;
- the classifier outputs and `browser-failures/REPORT-final1669-{313,311}.md`.

The closure evidence (`587bffb0…`) is kept separately in `run-587bffb0-closure/`.

### 13.7 Acceptance evidence summary (2026-12-09)

| Item | Completed engineering | Test evidence | Independent review | Decision requiring your acceptance |
|---|---|---|---|---|
| **F6** (`RISK_ENGINE_VERSION` 9: swap per rollover; sizing never rounds up to the minimum volume) | Done | Full runs on `587bffb0…` and `1669a1dd…`, both interpreters | Yes (§13.3) | Accept the v9 change, or object |
| **G9R-I1** (analysis identity, incl. F1, F3, F4, G9R-1) | Done | 49 dedicated tests; both full-run pairs | Yes (verdicts B, then C). Findings fixed; the fixes were not re-reviewed | Accept, or ask for a re-review of the fixes |
| **DQ-A** cost-evidence workbench (temporary journals only; never production) | Done | 117 unit + 7 browser tests; both full-run pairs | Yes. Findings fixed; the fixes were not re-reviewed | Accept, or ask for a re-review |
| **D1** browser-failure policy v2 (incl. D1-R1, D1-5) | Done | 34 tests; used on five real runs (§13.4, §13.6) | Yes, except D1-5 (self-reviewed) | Accept the policy as the regression standard; decide whether D1-5 needs independent review |
| **D2** P6.2b.8/.9/.10, B7.2 | Done (earlier) | Coverage map (§8); both full-run pairs | Reconciled (§8), not re-reviewed | Record acceptance (none is recorded yet) |

**D14: source-file hash (for your confirmation; not recorded on your behalf)**
- **File:** `EURUSDc_H1_201601030000_202611202100.csv` (repository root), 3,704,936 bytes, modified 2026-11-21 00:40:17 SAST.
- **Expected:** `83f60789b3fb2b9b1ae9293d0e6f5b8834e72f74a7e933251407c6eb91114489`, as recorded in `JOHANNA_EXNESS_EURUSDC_H1_SAMPLE_INSPECTION.md`, the outstanding-work register and §10.
- **Observed:** `83f60789b3fb2b9b1ae9293d0e6f5b8834e72f74a7e933251407c6eb91114489`, from `sha256sum` (re-run 2026-12-09 after the final runs), `certutil -hashfile … SHA256` and Python `hashlib`.
- **Result:** match. The value quoted in an earlier brief had characters 23 and 25 swapped; the recorded value and the file agree.
- **Status:** awaiting your confirmation.

## 12. Phase 7 closure status (updated 2026-12-09, end of the closure cycle)

**Phase 7 is not complete.** D15 remains an external evidence and approval dependency.

**Regression basis:**
- One clean full run per interpreter on tree `587bffb0…` (§13.4): 3.13.3, 6,453 passed and 1 skipped; 3.11.8 (rerun), the same.
- The original three-consecutive-runs target was reduced at the user's direction. That is weaker evidence and is not claimed as equivalent.
- One earlier 3.11 run is recorded as invalid (disk full).
- Later changes (D1-5 and the swap tests) were first covered by targeted runs (§13.5).
- **Final:** one clean full run per interpreter on the current tree `1669a1dd…` (§13.6). 3.13.3 and 3.11.8: 6,476 passed and 1 skipped each; D1 classification clean for both.

| Item | Implemented | Tested | Independently reviewed | Awaiting user acceptance | Blocked |
|---|---|---|---|---|---|
| F6 (`RISK_ENGINE_VERSION` 9) | Yes | Yes (full runs) | Yes (§13.3) | Yes (you may still object) | — |
| G9R-I1 (incl. F1, F3, F4, G9R-1) | Yes | Yes (49 tests; full runs) | Yes (verdicts B, then C; findings fixed; fixes not re-reviewed) | **Yes** | — |
| DQ-A cost-evidence workbench | Yes (temporary journals only) | Yes (117 + 7 browser; full runs) | Yes (findings fixed; fixes not re-reviewed) | **Yes** | — |
| D1 browser-failure policy v2 (incl. D1-R1, D1-5) | Yes | Yes (34 tests; used on three real runs) | Yes, except D1-5 (self-reviewed) | **Yes** | — |
| D2: P6.2b.8 / .9 / .10, B7.2 | Yes (earlier) | Yes (coverage map §8; full runs) | Reconciled (§8), not re-reviewed | **Yes** (no acceptance recorded) | — |
| D15 swap regression tests | Yes (tests only) | Yes (22; targeted and final full runs, both interpreters) | No | Yes | — |
| D6 strategy-parameter research plan | Documented | n/a | No | Yes (review) | Execution needs data (D11/D12, D-EV items) |
| M15 offline design | Documented | n/a | No | Yes (review) | D-EV-2/-3/-5/-11/-17/-19, D11, D12 unresolved |
| D14 source hash | Re-verified (§10) | n/a | n/a | **Awaiting your confirmation** (not recorded) | — |
| D15 cost evidence / Phase 7 | — | — | — | — | **Blocked:** external evidence and explicit approval through the D16 pathway |
| D3 deployment, D7 Git | — | — | — | — | **Deferred** until separately authorised |

**What remains before Phase 7 can be closed:**
1. D15 evidence supplied and approved through the production D16 pathway, under its own authorisation.
2. Your acceptance decisions on F6, G9R-I1, DQ-A, D1 and D2.
3. Your D14 confirmation.
4. Optionally: a re-review of the post-review fixes and more full runs if you restore the three-run target.

The three 2026-12-09 reports are filed as:
- `docs/plans/2026-12-09_AUTONOMOUS_BASELINE_READINESS_REPORT.md`
- `docs/plans/2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md`
- `docs/research/2026-12-09_PHASE6_ML_META_MODEL_SPECIFICATION.md`

Each is copied byte-for-byte from its draft.

No next-phase work (Phase 6 or Phase 8) was started.
