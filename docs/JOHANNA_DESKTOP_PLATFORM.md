# Johanna desktop platform: architecture, safety and operation

Status date: 2026-12-09. Branch `phase-2.1-live-market-analysis`, uncommitted. Owner decisions are
in `docs/plans/` and the handover addendum of 2026-12-09.

**What this version does:** Johanna is a desktop trading workstation with real accounts and roles.
It has three operating modes, eleven feature areas, account configuration that is checked against
the broker, multi-currency handling and a Gemini integration that is built but switched off.

**What it does not do:**

- It places no orders. `order_send` is not in the code base, and the only execution service is
  `DisabledExecutionService`, which refuses every order.
- It does not run schedulers.
- It does not change `COST_TERMS`.
- It does not migrate the journal schema.
- It makes no Gemini request. The deployment gate is off and no key is configured.

## 1. Architecture

```
Edge app window (python -m johanna.desktop)
   │  same-origin HTTP, session cookie + X-CSRF-Token
   ▼
AuthGate ── /auth/*  /api/admin/*        (johanna.backend.auth)
   ├── BackendAPI     /api/*            (existing market, analysis, risk, journal, ops routes)
   └── WorkspaceAPI   /api/workspace/*  (johanna.backend.workspace_api)
         ├── ControlService     modes, readiness, emergency stop, plans (backend.control)
         ├── ExecutionGateway   the only caller of ExecutionService.submit; re-runs the Risk Engine
         ├── AccountConfigService  profiles, broker reconciliation, history
         ├── Notebook / Sanctuary / Academy / News / Edge / Intelligence  (workspace_services)
         └── AI: AIUsageManager → GeminiProvider | TradingIntelligenceService | JohannaAssistantService
```

### Stores

None of the stores is inside the repository `data/`. The application refuses such paths at
startup.

| Store | Location |
|---|---|
| `accounts.sqlite3` | `%LOCALAPPDATA%\Johanna\` |
| `workspace.sqlite3` | Next to the account store |
| `ai.sqlite3` | Next to the account store |

### Frontend

The frontend is built from ES modules in `src/johanna/web/`:

- `shared/`, `public/`, `trader/` and `admin/` hold the modules.
- `styles/` holds the stylesheets. `tokens.css` defines the black, charcoal and lime palette.

Only files on the allowlist in `backend/api.py` (`_WEB_MODULES`, `_STYLES`) are served. The CSP
forbids inline scripts and styles.

### Desktop shell

Start the desktop window with:

```
python -m johanna.desktop
```

1. The launcher checks whether `GET /health` answers.
2. If it does not, the launcher starts `python -m johanna` in its own console.
3. It then opens Microsoft Edge in app mode with a dedicated profile in
   `%LOCALAPPDATA%\Johanna\desktop-profile`.

Closing the window does not stop the backend. The shell adds no privileges.

## 2. Accounts and roles

There are two roles:

- **Trader:** the Trader workspace, their own notebook, Sanctuary and Academy progress, lowering
  the operating mode and the emergency stop.
- **Administrator:** everything a Trader can do, plus the Admin workspace, users, audit, raising
  the operating mode, readiness, the AI settings and account configuration writes.

Permissions are declared in `backend/auth/permissions.py`. Authorisation is default-deny
(2026-12-09): a method and path that match no rule are refused for everyone, administrators
included, with 404. Every registered route has an explicit rule. Scheduler activation is locked
in the backend (roadmap RD-12): enabling the shadow scheduler is refused with 403 for every role,
and a stored "enabled" does not resume it at start-up. The frontend only hides what a role cannot use; the backend refuses it either way.

### Passwords and sessions

- Passwords are hashed with scrypt. Argon2id needs a new dependency and is pending approval.
- Sessions are kept on the server and can be revoked.
- Every write needs a CSRF token.

### First run

On first run, a one-time setup code is printed to the backend console. Nothing else exposes it.

## 3. Operating modes

There are three modes:

| Mode | Behaviour |
|---|---|
| **Manual** | The agent does nothing on its own. |
| **Assisted** | The agent prepares plans; each plan needs an administrator's explicit decision. |
| **Autonomous** | Permitted only after a fresh readiness check passes. Execution is still disabled in this version. |

**How modes are stored and changed:**

- The mode is persistent and changed only through the backend.
- Every change is audited.
- Raising the mode needs an administrator.
- Any signed-in user can lower the mode.

**Emergency stop:**

- Any signed-in user can engage the emergency stop from the top bar.
- It withdraws pending plans and prevents new entries.
- It reports open positions and orders for attention. It never closes them silently.
- Only an administrator can release it. Release returns the mode to Manual.

**What modes never affect:** every feature area works in every mode, and the Gemini settings are
independent of the modes in both directions.

**Execution path:**

- `ExecutionGateway` is the only caller of `submit`. A static test checks this.
- The gateway re-runs `application.risk_proposal` before any submission.
- The configured service is `DisabledExecutionService`.

## 4. Feature areas

Trader-first redesign (2026-12-09). The trader navbar has Home · Opportunities · Positions · Markets · Journal, and More holds the rest. Engine diagnostics moved to the Admin workspace:
- Market Operations (`market-ops`, the former dashboard);
- How the Engine Works (`engine-flow`);
- Risk Proposals (`risk`);
- Decision Log (`signals`).

See `plans/2026-12-09_TRADER_FIRST_UX_FINAL_REPORT.md`.

| Area | Page id | Backed by |
|---|---|---|
| Home | `overview` | last cycle (`/control/scan`), plans, account summary, journal trades, quotes, calendar (read-only; no risk evaluation) |
| Opportunities | `trading` | control scan, plans, AI assessments (shadow) |
| Risk Protection | `guardrails` | active Risk Engine policy, current operating mode |
| Results by Setup | `edge` | journal logbook statistics (paged, read-only) |
| Journal | `history`, `notebook` | trade journal; personal notes and trade plans with links |
| News | `news` | economic calendar relevance and event risk. Headlines come from owner-authorised public RSS/Atom feeds (`integrations.news_sources`), and are off by default |
| Notebook | `notebook` | versioned notes, plan metrics (reward:risk) |
| Ask Johanna | `intelligence` | assistant (Gemini, read-only) + deterministic evidence explanations (no AI) |
| Sanctuary | `sanctuary` | routine checklist, mood, focus, reflection, streaks |
| Academy | `academy` | six ordered modules, quizzes graded on the server (pass mark 80%) |
| Performance | `performance` | journal performance |

The Settings section has two further pages:

- **Account Configuration** (`account-config`). Anyone can read it; only administrators can
  change it.
- **AI & Intelligence** (`ai-settings`). Administrators only.

## 5. Account configuration and multi-currency

**Profiles and reconciliation:**

- An account profile stores the values the user supplies.
- Broker values (MT5) always take precedence.
- Every field shows its source, status (verified, user-provided, conflict, stale, unverified or
  missing) and the time it was observed.
- Discrepancies are explained, with their impact.

**Changes:**

- Changes to material fields are refused while the mode is Autonomous.
- A material change invalidates readiness.
- The change history is append-only.
- The account number is stored only as a keyed digest; the page shows a masked hint.

**Currencies:**

- USC is fully supported.
- ZAR is supported in configuration and display only:
  - The Risk Engine fails closed for ZAR, because no tick value confirms the account currency unit
    and there is no USD/ZAR conversion source.
  - Cost evidence covers USC only.
  - The journal's currency CHECK allows only `USC` and `USD`, so ZAR journal records stay blocked
    until a migration is approved.

## 6. Gemini intelligence

### Capabilities

There are two separate capabilities over one provider layer.

**`TradingIntelligenceService` (shadow only):**

- It assesses an identified candidate (TC2/BR1/RR3/LS1) as exactly one of `SUPPORTIVE`, `NEUTRAL`,
  `CAUTION` or `INSUFFICIENT_EVIDENCE`.
- It never approves a trade, changes prices, sizes or eligibility, or executes. It imports nothing
  from the risk, gateway or plan modules, and it is not combined with any other score.
- If context is insufficient, it records `INSUFFICIENT_CONTEXT` without making a call.
- An assessment is reused when the candidate, prompt version and context hash all match.
- Historical candidates never receive present-day news.

**`JohannaAssistantService` (read-only):**

- It is a conversational assistant.
- Its context is filtered by role on the backend. Cost data, for example, is administrator only.
- Its answers must cite the references it was given, and it states what it could not retrieve.
- When it is disabled or unavailable, it refuses before storing anything.

**Shared parts:**

| Part | What it does |
|---|---|
| `GeminiProvider` | Talks to the API through urllib with a timeout. Retries at most 2 times, and only on 429, 5xx or a timeout. Never switches model. |
| Context builder | Redacts personal data and labels the provenance of each item: live, historical, derived, user-provided or missing. |
| Response validators | Strict schemas: `johanna.ti.v1` and `johanna.assistant.v1`. A response with extra keys, unknown enum values or unknown references is rejected and recorded as `INVALID_RESPONSE`. |
| `AIUsageManager` | Applies the switches, the deployment gate, rate limits (per minute, per day, per user per hour), the in-flight count, and usage and cost records. A cost is recorded only when the administrator has entered prices. |
| Journal (`ai.sqlite3`) | Append-only assessments, settings events and usage; conversations and messages. |

### Settings

The settings are on the AI & Intelligence page.

**Switches:** three switches, all off by default.

- The **master switch**, when off, stops every request; history is kept.
- **Trading Intelligence**, when off, leaves quantitative evaluation unchanged. A missing
  assessment is never treated as supportive.
- **Assistant**, when off, disables the input and explains why; history is kept.

**Precedence:** the master switch overrides both capability switches. Each capability is in
exactly one state, chosen in this order:

1. `DISABLED` if the master switch is off.
2. `DISABLED` if the capability switch is off.
3. `UNAVAILABLE` if the provider is not configured.
4. `ENABLED` otherwise.

**Changes:**

- Only administrators can change the settings, and the backend enforces this.
- Updates use a version compare-and-swap.
- Disabling while a request is in flight needs confirmation.
- Every change is audited with the administrator, the time, and the previous and new values. It
  goes both to `ai_settings_events` and to the authentication audit (`AI_SETTINGS_CHANGED`).

**Model and limits:** the model, timeout, retries, rate limits, conversation retention and prices
are configurable.

### Provider configuration

Requests stay impossible until **both** of these are true. The page shows each one separately.

1. `johanna.toml` has `[integrations] gemini_enabled = true`. It is shipped as `false`.
2. The environment variable `JOHANNA_GEMINI_API_KEY` is set for the backend process.

**The API key:**

- It is never entered in, shown in or sent to the frontend.
- It is never logged and never stored in source or docs.
- It is sent only in the `x-goog-api-key` header.

**Status:** the AI & Intelligence page shows one of three provider states, plus the last successful
request and recent errors:

- `DISABLED_BY_DEPLOYMENT`
- `NOT_CONFIGURED`
- `CONFIGURED`

**No paid calls have been made.** Automated tests use `MockProvider` only. Real calls are not
authorised in this version.

## 7. Workspace API

All routes are under `/api/workspace`. In the table, T = any signed-in account and
A = administrator.

| Method | Route | Role |
|---|---|---|
| GET | control, control/events, control/attention, control/scan, control/plans | T |
| POST | control/mode (lowering: T; raising: A, enforced in the service), control/emergency-stop | T |
| POST | control/emergency-release, control/readiness, control/scan, control/plans/{id}/decision | A |
| GET | account, account/fields, account/history | T |
| POST | account/refresh | T |
| POST | account/profiles, account/profiles/{id}, account/profiles/{id}/activate | A |
| GET/POST | notebook, notebook/{id}, notebook/{id}/delete (own records only) | T |
| GET/POST | sanctuary, sanctuary/routine, sanctuary/check-in | T |
| GET/POST | academy, academy/lessons/{id}, academy/lessons/{id}/attempt | T |
| GET | news, edge, intelligence/briefing | T |
| POST | intelligence/ask (deterministic, no AI) | T |
| GET | ai/status (admin view for administrators), ai/candidates, ai/assessments | T |
| POST | ai/settings, ai/assessments | A |
| GET/POST | ai/conversations, ai/conversations/{id}, ai/conversations/{id}/delete, ai/ask | T |

## 8. Security summary

- **Authentication:** every API route needs a session, except `/`, `/assets/*`, `/health` and the
  sign-in, setup and logout routes.
- **CSRF:** every write needs the header.
- **Sign-in throttling:** failed sign-ins are rate-limited per key, which delays further
  attempts. Accounts are not locked.
- **Least privilege:** what a Trader can reach is restricted on the backend. This includes the
  restricted cost evidence and the assistant context.
- **Secrets:** they live only in environment variables. Assistant input is redacted for emails,
  long tokens and long digit runs before any provider call.
- **Protected data:** no store may be inside `data/`, and production journals and evidence are
  untouched.

## 9. Rollback

The application can be rolled back without touching protected data.

1. **Code:** the pre-transformation tree is preserved in
   `..\Johanna-pre-transformation-backup-2026-12-09`. Its `TREE_FINGERPRINT.txt` lets you verify
   the copy. Nothing has been committed, so `git restore`/`git stash` on this branch also returns
   to `HEAD`. Run those only after you decide; untracked files would need to be kept separately.
2. **Data:** the new stores live outside the repository. The previous code ignores them. To start
   over, delete them, after backing them up if you want the history:
   - `workspace.sqlite3`
   - `ai.sqlite3`
   - `accounts.sqlite3`
3. **Unchanged by this work:** production `data/`, the journal schema, `COST_TERMS`, services and
   schedulers.

## 10. Known limitations

**Approvals pending:**

- **Argon2id:** scrypt is used instead; Argon2id needs a new dependency.
- **Journal currency migration:** ZAR journal records stay blocked by the CHECK constraint.
- **Real Gemini calls:** none are made; the provider is wired but gated off.

**Functional gaps:**

- **ZAR risk sizing:** it fails closed until a confirmed unit and conversion source exist.
- **Costs:** evidence covers USC only.
- **Headlines:** the feed reader is built. No source is authorised, so the News page shows the
  calendar plus the reason headlines are off (`plans/2026-12-09_NEWS_SOURCES_INTEGRATION_PLAN.md`).
- **Assessment display:** assessments appear on the Trading opportunity cards, the Agent page, and
  inside Decision Log and Trade Journal entries (matched by symbol and time window, read-only).
  Matching is approximate: an assessment is shown when its symbol and time fall in the entry's
  window, not by a stored link.
- **Percent of balance:** Performance shows net results as a percentage of the current verified
  balance, not the balance at the time of each trade (no balance history is recorded).
- **Roadmap:** see [`JOHANNA_ROADMAP.md`](JOHANNA_ROADMAP.md) for what remains, including the
  execution engine, which is not built.

**Platform constraints:**

- **Sign-in rate limiter:** it runs in memory and is rebuilt at start-up from the sign-in audit
  (B-3, 2026-12-09), so a restart grants no fresh attempts. Setup-code attempts are not audited,
  so they stay in memory only. The AI rate limits are counted from the persisted usage records.
- **Desktop shell:** it needs Microsoft Edge, and falls back to the default browser without it.
