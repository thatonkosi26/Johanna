# Johanna desktop transformation and Gemini integration: final report

Date: 2026-12-09. Branch `phase-2.1-live-market-analysis`. Nothing has been committed.
For the architecture, operation and rollback reference, see
[JOHANNA_DESKTOP_PLATFORM.md](JOHANNA_DESKTOP_PLATFORM.md). Screenshots of the main screens are in
[screenshots/desktop-2026-12-09/](screenshots/desktop-2026-12-09/).

This report answers the 16 items requested in the Gemini requirement, then lists the open
decisions.

## 1. Final Gemini architecture

```
            ┌──────────────────────────── AIUsageManager ────────────────────────────┐
request ──► │ switches (master → capability) · deployment gate · rate limits (min/day/│
            │ user-hour) · in-flight count · usage + cost records · settings audit    │
            └───────────────┬───────────────────────────────────────┬────────────────┘
                            │                                       │
         TradingIntelligenceService                     JohannaAssistantService
         (shadow assessment of a candidate)             (read-only conversation)
                            │                                       │
              context.trading_context              context.assistant_context(role)
              (provenance, temporal, missing)      (role-filtered evidence, references)
                            │                                       │
                            └──────────── GeminiProvider ───────────┘
                                 (urllib, x-goog-api-key header, timeout,
                                  ≤2 retries on 429/5xx/timeout, one model)
                                             │
                            schemas.validate_* (strict; reject on any deviation)
                                             │
                                ai.sqlite3 (append-only journal)
```

### Shared components

| Component | What it does |
|---|---|
| `GeminiProvider` | Sends requests to the Gemini API. `MockProvider` stands in for it in all tests. |
| Context builder | `context.py`: assembles context, redacts it and labels provenance. |
| Response validator | `schemas.py`: validates every response against a strict schema. |
| `AIUsageManager` | `manager.py`: enforces switches, gates and limits, and records usage. |
| AI journal | `persistence/ai_store.py`: stores assessments, conversations, settings and usage. |

### Placement in the product

- **Workspace composition:** the AI services are wired into `backend/workspace_api.py`
  (`Workspace`).
- **Routes:** every AI route is under `/api/workspace/ai/*`, behind the authentication gate.
- **No background calls:** there is no scheduler and no per-tick call. Every request comes from a
  user action.

## 2. Trading Intelligence and Johanna Assistant

| | Trading Intelligence | Johanna Assistant |
|---|---|---|
| Purpose | Contextual, shadow-only assessment of an identified candidate (TC2/BR1/RR3/LS1) | Read-only conversation: markets, decisions, education, research, platform help |
| Output | One of `SUPPORTIVE`, `NEUTRAL`, `CAUTION`, `INSUFFICIENT_EVIDENCE`, plus explanation, evidence, uncertainties and a self-assessed (uncalibrated) confidence | An answer, the references it used and what it could not retrieve |
| Who starts it | An administrator, per candidate, from the Trading page | Any signed-in user, on the Johanna Intelligence page |
| Authority | None. It never changes prices, size, eligibility or ranking, approves nothing and executes nothing. It imports nothing from the risk, gateway or plan modules. | None. It cannot change state; it only reads role-filtered evidence. |
| Where shown | Trading opportunity cards, Agent page (latest five), Decision Log detail, Trade History detail | Johanna Intelligence page: chat with history, copy, new conversation and delete |
| Switch | `trading_intelligence_enabled` | `assistant_enabled` |

Both capabilities sit under the master switch. They are independent of each other and of the
operating mode.

## 3. Files created, moved, modified and removed

Git shows about 290 untracked, 171 modified and 137 deleted paths. Most of the deleted and
untracked entries are the same files: the internal restructure moved the old flat modules into
packages, which Git records as one deletion plus one new file each. The pre-transformation tree is
preserved in `..\Johanna-pre-transformation-backup-2026-12-09`, with `TREE_FINGERPRINT.txt`.

### Moved (restructure, behaviour unchanged)

The old `src/johanna/*.py` modules and `analysis/` and `adapters/` moved to these packages:

| Package | Contents |
|---|---|
| `backend/` | `api`, `application`, `server`, `services`, `operations`, `data_services`, `risk_service` |
| `infrastructure/` | `config`, `logging_config`, `time`, `fsutil`, `instance_lock`, `notifications` |
| `integrations/` | `adapters/*`, `collectors`, `ingestion`, `live_market`, `ticks`, `mt5_smoke` |
| `intelligence/` | `analysis/*`, decision cycle, opportunities, coordination, shadow, event risk, correlation |
| `execution/` | `trade_logbook`, `trade_links`, `reconciliation`, `broker_monitoring` |
| `persistence/` | journal, app store, evidence, market data, quality, replay registry, trading config, backups |
| `risk/` | Risk Engine, costs, currency, account intelligence, activation and autonomy policy |
| `domain/` | contracts |

The frontend moved from `web/modules/*.js` and `web/styles.css` to these folders:

- `web/shared/`
- `web/public/`
- `web/trader/`
- `web/admin/`
- `web/styles/`

### Created: backend

| Area | Files |
|---|---|
| Authentication | `backend/auth/` (gate, permissions, service, passwords); `persistence/accounts.py` |
| Operating modes and plans | `backend/control.py`, `risk/operating_modes.py` |
| Account configuration | `backend/account_config.py` |
| Workspace router and services | `backend/workspace_api.py`, `backend/workspace_services.py`; `persistence/workspace_store.py` |
| Gemini | `intelligence/ai/` (`provider`, `schemas`, `context`, `manager`, `trading_intelligence`, `assistant`); `persistence/ai_store.py` |
| Explanations, edge, course content | `intelligence/explainer.py`, `intelligence/edge.py`, `content/academy.py` |
| Desktop shell | `desktop/__init__.py`, `desktop/__main__.py` |

### Created: frontend

| Folder | Files |
|---|---|
| `web/shared/` | `workspace.js`, `autonomy.js`, `ai_annotations.js` |
| `web/trader/` | `trading.js`, `features.js` (Edge, News, Notebook, Sanctuary, Academy), `intelligence.js` |
| `web/admin/` | `account_config.js`, `ai_settings.js` |
| `web/public/` | `landing.js`, `auth.js` |
| `web/styles/` | `workspace.css` |

### Created: tests

| Area | Test files |
|---|---|
| Gemini, modes, workspace | `test_gemini_ai.py`, `test_operating_modes.py`, `test_account_configuration.py`, `test_workspace_features.py`, `test_risk_engine_zar.py` |
| Launcher | `test_desktop_launcher.py` |
| Browser | `test_browser_auth.py`, `test_browser_workspace.py` |
| Shared fixtures | `workspace_fixtures.py`, `auth_fixtures.py` |

### Created: documents

- `docs/JOHANNA_DESKTOP_PLATFORM.md`
- this report
- `docs/screenshots/desktop-2026-12-09/` (14 images)

### Modified

| Area | Files |
|---|---|
| Frontend | `web/index.html` (mode button, emergency stop, stylesheet); `web/shared/state.js` (sections, aliases); `web/shared/pages.js`; `web/shared/navigation.js`; `web/trader/agent.js`, `guardrails.js`, `decisions.js`, `trades.js`, `overview.js`, `performance.js` |
| Backend | `backend/api.py` (asset allowlist) |
| Packaging | `pyproject.toml` (package data now covers the module folders and `styles/`) |
| Documentation | `README.md` (introduction rewritten) |
| Tests | Tests updated for the new paths, navigation and authentication |

### Removed

`web/styles.css` and `web/modules/` were replaced by the folders above. Copies are in the backup.

## 4. Backend endpoints and permissions

The full table is in [JOHANNA_DESKTOP_PLATFORM.md §7](JOHANNA_DESKTOP_PLATFORM.md). AI routes
(T = any signed-in account, A = administrator):

| Method | Route | Role | Notes |
|---|---|---|---|
| GET | `/api/workspace/ai/status` | T | Administrators also receive settings, provider, usage, errors and history |
| POST | `/api/workspace/ai/settings` | A | Version compare-and-swap; needs `confirm` while a request is in flight; audited |
| GET | `/api/workspace/ai/candidates` | T | Candidates from the last scan |
| GET | `/api/workspace/ai/assessments` | T | Filters: `candidate`, `symbols` (≤4), `since`, `until`, `limit` (1–50); `raw_response` for administrators only |
| POST | `/api/workspace/ai/assessments` | A | Assess one candidate (shadow only) |
| GET | `/api/workspace/ai/conversations[/{id}]` | T | Own conversations only |
| POST | `/api/workspace/ai/conversations/{id}/delete` | T | Own conversations only |
| POST | `/api/workspace/ai/ask` | T | Assistant; refused before anything is stored when it is not enabled |

Every other workspace route (control, account, notebook, Sanctuary, Academy, news, edge,
deterministic intelligence) is in the platform document.

## 5. UI screens and workflows

All screens use the black, charcoal and lime design.

### Top bar

- The current operating mode, read from the backend. It opens the mode dialog, which offers the
  three modes, readiness, and release of the emergency stop.
- An emergency **Stop** button.

### Trading

- Key figures, ranked opportunities and agent plans.
- An administrator can run "Evaluate now", approve or reject plans, and request a Gemini assessment
  when Trading Intelligence is enabled.
- Every assessment is labelled "Gemini · shadow-only".

### Johanna Intelligence

- **Conversations list:** create, open and delete conversations.
- **Chat:** each answer has an AI-generated label, references, "could not retrieve" notes and copy.
  The panel shows loading, disabled and unavailable states. When the assistant is off, the input is
  disabled with the reason.
- **Evidence explanations panel:** labelled "not AI" and always available.

### Shadow annotations

Recorded assessments for the instrument and time window, labelled "SHADOW · ADVISORY". The window is
always stated.

| Screen | Assessments shown |
|---|---|
| Decision Log detail | During the decision's observation period, one hour either side |
| Trade History detail | The 24 hours before the first entry |
| Agent | The five most recent |

### AI & Intelligence (administrators)

- Three switches with descriptions, and the state of each capability (ENABLED, DISABLED or
  UNAVAILABLE).
- Provider panel: deployment gate, key present or not, connection, last success.
- Model and limits form: model, timeout, retries, rate limits, retention, and prices you enter
  yourself.
- 30-day usage and estimated cost, recent errors, and the audited change history.
- Disabling while a request is in flight asks for confirmation.

### Account Configuration

- Setup wizard, pre-filled from MT5.
- Every field shows its source, status and the time it was observed. Discrepancies are explained.
- Recalibration notice after a material change; append-only history; switching between several
  accounts.

### Other areas

- News & Events, Notebook, Edge, Sanctuary and Academy (graded quizzes, ordered modules).
- Guardrails and Agent show the live mode.
- The dashboard account card shows the account currency and the exact USD value of a cent balance.
  It shows that value only when tick values confirm the cent unit; otherwise it says why not.
- Performance shows results in R, and net result as a percentage of the current verified balance.

## 6. Structured response schemas

Both schemas are sent to Gemini as `responseSchema` and validated strictly on return
(`intelligence/ai/schemas.py`).

### `johanna.ti.v1` (Trading Intelligence)

| Field | Rule |
|---|---|
| `schema_version` | Must equal `johanna.ti.v1` |
| `classification` | One of `SUPPORTIVE`, `NEUTRAL`, `CAUTION`, `INSUFFICIENT_EVIDENCE` |
| `explanation` | Bounded length |
| `supporting_evidence`, `contradicting_evidence`, `uncertainties` | Bounded lists of bounded strings |
| `references` | Must be a subset of the context references actually provided |
| `confidence` | `{label: low\|medium\|high, note}`; stored with `calibrated=false` |

### `johanna.assistant.v1` (Assistant)

| Field | Rule |
|---|---|
| `schema_version` | Must equal `johanna.assistant.v1` |
| `answer` | Bounded length |
| `references` | Must be a subset of the references provided |
| `unavailable` | List of what could not be retrieved |

### Rejection

A response is rejected for any extra key, a wrong type, an unknown enum value, an invented
reference, an over-length value or invalid JSON. Trading Intelligence stores the rejection as
`INVALID_RESPONSE`. The Assistant shows an explicit notice and presents nothing as an answer.

## 7. Audit and provenance

### Separate append-only records in `ai.sqlite3`

- `ai_assessments`: an update trigger refuses changes, and `mode` is fixed to `SHADOW`. Each record
  stores the provider, model, prompt version, schema version, context hash, full context,
  validation result, status and requester.
- `ai_settings_events`: the administrator, time, previous values and new values.
- `ai_usage`: no updates. Each record stores the capability, user, status, tokens, latency, cost
  (only if prices are configured) and error.
- `ai_conversations` and `ai_messages`: each assistant message stores its model, prompt version,
  references and "unavailable" list.
- Settings changes are also written to the authentication audit as `AI_SETTINGS_CHANGED`.

### Provenance

- Every context item is labelled live, historical, derived, user-provided or missing.
- The context records its temporal basis.
- A historical candidate never receives present-day calendar or news context.
- Missing inputs are listed explicitly.
- Insufficient context means no call is made and an `INSUFFICIENT_CONTEXT` record is stored.

### Redaction and secrets

- Emails, long tokens and long digit runs are redacted before any provider call.
- The API key is never stored, logged or returned.

### Prompt versions

- `ti-prompt-2026.12.1`
- `assistant-prompt-2026.12.1`

## 8. Python test results (3.13 and 3.11)

Final regression on the repository source as fingerprinted at 19:40 on 2026-12-09 (421 files, fingerprint `4b9f13d102c428c9…`). The source was not modified during the run. Command: `pytest -p no:cacheprovider -q -rfEs -m "not browser"`.

| Interpreter | Result | Duration |
|---|---|---|
| Python 3.13.3 (`.venv`) | **6,389 passed, 1 skipped, 0 failed** (261 browser tests deselected) | 1,670.61 s |
| Python 3.11.8 (`.venv311`) | **6,389 passed, 1 skipped, 0 failed** (261 deselected) | 1,779.01 s |

The one skip is `tests/test_journal_store.py:107` ("POSIX chmod"), which is expected on Windows.

**Earlier runs, kept for the record:**
- An earlier full 3.13 run (15:18) had 1 failure: `test_auth_security.py::test_production_composition_always_includes_the_gate`. The final runs above include that test, and it passed on both interpreters.

**Not included:** the trader-first UX redesign, the administrator dashboard and engine-flow page, News, the Assistant improvements, the A-1 design tokens, and the B-2 / B-3 security work. That work was developed afterwards in a separate working copy and has not been copied into the repository yet. It has its own validation, recorded in the master programme register.

## 9. Frontend and browser regression

Same fingerprinted source. Command: `pytest -p no:cacheprovider -q -rfEs -m browser` (Python 3.13, headless Chromium-family browser).

| Run | Result | Duration |
|---|---|---|
| Final (20:38 to 20:56) | **261 passed, 0 failed** | 1,096.98 s |

**Earlier run, kept for the record:** a browser run at 16:27 had 17 failures. They were in `test_browser_auth` (1), `test_browser_cost_workbench` (7), `test_browser_p7` (1), `test_browser_r45_decision` (2), `test_browser_redesign` (4) and `test_browser_trades` (2).
- All 17 were rerun on their own at 16:31: **17 passed** in 57.55 s.
- The final full run above had no failures.

The pattern (all failing during a long concurrent run, all passing on their own) is consistent with load-related timing. This is an inference, not a diagnosed cause. Browser timing robustness stays an open item in the register.

## 10. Provider configuration requirements

1. Create a Gemini API key in Google AI Studio and review billing.
2. Set `JOHANNA_GEMINI_API_KEY` in the backend's environment. Never put it in `johanna.toml`, source
   or docs.
3. Set `[integrations] gemini_enabled = true` in `johanna.toml`. It is shipped as `false`.
4. Restart the backend.
5. As an administrator, open AI & Intelligence and check that the provider shows `CONFIGURED`.
6. Turn on the master switch, then the capabilities you want. Optionally enter prices and adjust the
   limits. The defaults are 10 requests a minute, 200 a day and 30 per user an hour.

## 11. Features that work with mocks (tested)

All of the following are covered by tests using `MockProvider`:

- the validation pipeline
- shadow assessments, including duplicate reuse, insufficient context, unavailable and invalid
  records
- the assistant with history, references, the role-filtered context and privacy
- switches, precedence, confirmation and audit
- rate limits, usage records and the cost calculation
- redaction
- history filters
- the disabled and unavailable UI states
- the bounded retry policy

## 12. Features requiring actual Gemini configuration

- Real assessments and answers.
- Real token counts and latency, and cost estimates from them (you also need to enter prices).
- Confirmation that Gemini's structured output accepts both `responseSchema` definitions exactly.
  This is untested against the live API. If it fails, it surfaces as `INVALID_RESPONSE` or a
  provider error and nothing breaks.
- Confirmation that the default model name `gemini-2.5-flash` is still offered.

## 13. Known limitations

**Approvals pending:**

- **Argon2id:** scrypt is used instead; Argon2id needs a new dependency.
- **ZAR journal records:** blocked by the journal's currency CHECK until a migration is approved.
- **Real Gemini calls:** none have been made.

**Functional gaps:**

- **ZAR risk sizing:** it fails closed, because the unit is not confirmed by tick values and there
  is no USD/ZAR conversion source.
- **Costs:** evidence covers USC only.
- **Headlines:** there is no headline provider; News shows the calendar and says headlines are
  unavailable.
- **Matching assessments to records:** the Decision Log and Trade History match by symbol and time
  window. The scan's opportunity id is not stored in those journal records, and the window used is
  always stated.
- **Percent on Performance:** it is relative to the current balance. It is not a time-weighted
  return and ignores deposits and withdrawals; the page says so.

**Platform constraints:**

- **Sign-in rate limiter:** it runs in memory. The AI limits persist, because they are counted from
  the usage records.
- **Desktop shell:** it needs Microsoft Edge, and falls back to the default browser without it.
  Closing the window does not stop the backend.

## 14. The Risk Engine remains authoritative

- Trading Intelligence imports nothing from the risk, gateway or plan modules (a static test checks
  this). It cannot change a candidate, its size, ranking or eligibility. Tests confirm the scan,
  plans and Risk Engine calls are unchanged after an assessment.
- `ExecutionGateway` is the only caller of `ExecutionService.submit`, also checked statically. It
  re-runs `application.risk_proposal` before any submission.
- The configured service is `DisabledExecutionService`, which refuses every order.
- AI availability never affects Manual functionality, strategies, analysis or the Risk Engine.

## 15. No live calls, live trading or autonomous execution

- **Gemini:** no request was made. Tests use mocks only, the shipped gate is
  `gemini_enabled = false` in both config files, and no key is configured.
- **MT5:** there was no connection to the live account. Browser tests use the fake terminal.
- **Orders:** `order_send` appears nowhere in the code base, and no order path exists.
- **Autonomy:** Autonomous mode was not activated. It needs a fresh passing readiness check, and
  execution stays disabled in every mode.
- **Schedulers:** no scheduler or monitoring was started.

## 16. Protected boundaries preserved

- **Production `COST_TERMS`:** unchanged (`CostTerms(components=(), holding={})`).
- **Journal schema:** no migration.
- **Protected data:** `data/` was untouched, and no store may be placed inside it (the guard is
  tested).
- **Evidence:** none deleted or overwritten.
- **Dependencies:** none added. scrypt comes from the standard library; Argon2id awaits approval.
- **Deployment:** no deployment and no service restart.
- **Git:** no commit or push.
- **Existing tests:** none weakened. Tests were updated only to follow the new file locations and
  the real sign-in. Some were strengthened: the composition test now also checks the workspace
  router.

## Your decisions

1. **Argon2id:** approve the dependency, or keep scrypt.
2. **Gemini:** authorise real calls when you are ready. Section 10 lists the steps.
3. **Journal currency migration:** decide whether to allow ZAR journal records.
4. **Git:** commit and push when you have reviewed the changes.
