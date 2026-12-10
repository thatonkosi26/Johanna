# Handover addendum — 2026-12-09

Extends `docs/CLAUDE_HANDOVER_2026-12-07.md`. The authoritative record of this cycle is `docs/JOHANNA_LEDGER_RECONCILIATION_2026-12-08.md`: decisions §4, work §6–§11, regression §3, readiness §12.

> **Roadmap (added 2026-12-09, later).** The single authoritative roadmap is now [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md). It resolves handover R13/R14 ("Gemini sequencing unresolved"): Gemini Trading Intelligence and the Johanna Assistant were implemented with mocked tests under the desktop authorisation and are a separate workstream (WS8, Gate D); roadmap Phase 6 remains ML (U-1, deferred). Real Gemini calls still need separate approval. The 2026-12-09 desktop work is recorded in `JOHANNA_DESKTOP_TRANSFORMATION_REPORT_2026-12-09.md`.

> **Roadmap decisions (2026-12-09, latest).** Decisions RD-0 to RD-9 are in `JOHANNA_ROADMAP.md` §23. For the next session:
> - **Multi-pair:** the architecture is approved (RD-7, roadmap §8.10). Its proposed sequence MP-1 to MP-7 awaits the owner's review; MP-5 changes accepted contracts and needs a decision.
> - **Default-deny:** authorisation was remediated in `backend/auth/permissions.py` and `gate.py` (RD-9) and needs independent review.
> - **Scheduled scanning:** may be built (RD-2) but must stay inactive.
> - **Activation lock (RD-12):** scheduler activation is locked in `intelligence/shadow_evaluation.py`, via `activation_authorised`, which defaults to False and is never set by the application. Tests simulate approval only through `tests/shadow_activation.py`.
> - **RD-10:** the proposal (`docs/plans/2026-12-09_RD10_PER_INSTRUMENT_DECISION_ISOLATION_PROPOSAL.md`) is approved in principle, and owner decisions RD-10.1 to RD-10.3 are resolved (§9 of the proposal). **Implementation is deferred.** The order is:
>   1. the UI/UX transformation and restructure;
>   2. the Phase 7 independent reviews and acceptance decisions;
>   3. revisit RD-10 against the restructured code;
>   4. implement it with A1 to A16 plus a full regression.
>
>   When implementing: use the integer version bumps, not a string id; never use broad exception handling for the instrument-level classification; never let a failed instrument count as zero exposure.
> - **Order of work (RD-16):**
>   1. finish the UI/UX redesign and restructure;
>   2. the Phase 7 reviews and acceptance decisions;
>   3. then revisit MP-1 to MP-4.
> - **Not authorised:** real-account read-only access (RD-15).
> - **Reviews (RD-13):** do not mark any of Claude's own changes as reviewed.

## State at handover

- **Nothing was committed, pushed, deployed or restarted.** The production backend (PID 24932, started 2026-12-06) and its workers were not touched and predate all of this work.
- **No access to:** MT5, `data/`, the production journal or registry, providers, schedulers. No research evidence was deleted.
- **Tree:** the closure full runs used `587bffb0…` (one clean run per interpreter, reduced from three at the user's direction; ledger §13.4). The current tree is `1669a1dd…`; it adds only the D1-5 classifier fix and the D15 swap tests, covered first by targeted runs (ledger §13.5), then by one clean full run per interpreter on `1669a1dd…` (6,476 passed, 1 skipped each; ledger §13.6). Run evidence is in `docs/evidence/phase7-closure-2026-12-09/`.
- **Disk space:** the first 3.11 closure run failed because drive C: filled up. Check free space (≥ 10 GB) before a full run.

## What exists now

| Item | Where | Status |
|---|---|---|
| DQ-A cost-evidence workbench | `src/johanna/cost_workbench.py`, `api.py` routes, `web/modules/cost_workbench.js`; tests `test_cost_workbench.py`, `test_browser_cost_workbench.py` | Temporary journals only; production writes disabled in code. Reviewed, findings fixed; not accepted |
| D1 browser-failure policy | `tests/browser_failure_policy.py`, `tests/conftest.py`, `tests/browser_harness.py`, `scripts/classify_browser_failures.py` | In force for regression reporting (ledger §7). Reviewed, fixed; not accepted |
| G9R-I1 | `risk_engine._analysis_identity_blocks`; `test_g9r_i1_analysis_identity.py` | Reviewed (B), F1/F3/F4 fixed; F6 resolved: `RISK_ENGINE_VERSION` 9 (ledger §13.1); not accepted |
| D2 reconciliation | Ledger §8; `B72_IMPLEMENTATION_REPORT.md` placeholders filled | No acceptance recorded |
| D6 plan | `docs/JOHANNA_D6_STRATEGY_PARAMETER_RESEARCH_PLAN.md` | Documentation only |
| M15 offline designs | `docs/JOHANNA_M15_OFFLINE_DESIGN_2026-12-08.md` | Documentation only |
| D14 evidence | Ledger §10 | Presented; not confirmed |

## How to report a full regression from now on

1. Run both interpreters with `JOHANNA_BROWSER_FAILURE_DIR` and `JOHANNA_BROWSER_RUN_ID` set. Failed browser tests are recorded automatically.
2. Save each run's pytest output with an `exit=<code>` line appended.
3. Run `python scripts/classify_browser_failures.py --dir <dir> --run-id <that run's id> --rerun --python <interpreter of that run> --pytest-log <that run's output> --report <dir>/REPORT-<run id>.md`.
   - `--pytest-log` requires `--run-id`.
   - The report shows the raw pytest result unchanged and excludes only that run's ENVIRONMENTAL failures.
   - An interrupted run fails closed.
4. Report the raw counts **and** the classification report. Exit 0 from the classifier means nothing still counts for that run.

## Open decisions for the user

1. **F6:** resolved 2026-12-09 as a bump to 9 (ledger §13.1). Recorded windows keep r8 keys; you may still object.
2. Acceptance of G9R-I1, the DQ-A workbench, the D1 policy, and P6.2b.8/.9/.10 and B7.2. Optionally a re-review of the DQ-A/D1 fixes first, and more clean full runs if you require three consecutive runs per interpreter.
3. **D15:** supply the evidence and approve it through the production D16 pathway, under separate authorisation. Phase 7 cannot complete before this; Phase 6 waits on Phase 7.
4. **D3:** a restart to deploy, when you choose. No migration is needed (schema v6).
5. **D14:** confirm or reject the reference hash.
6. The M15 and D6 decisions listed in their documents (D-EV-2/-3/-5/-11/-17/-19, D11/D12, D6 E0–E7).
7. **D7:** commit and push, if and when you want them.

**Verdict:** not ready for the next phase (ledger §12). No next-phase work was started.
