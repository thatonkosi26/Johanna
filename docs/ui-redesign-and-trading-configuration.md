# UI/UX Redesign and Trading Configuration (1 December 2026)

Status: **implemented, awaiting independent review.** This document records what was built. It
does not accept the work, change the Phase 2 roadmap, touch the L-P3 remediation or the
feature-freeze gate, or enable anything.

## 1. Scope and safety

This is a presentation layer plus one display-only configuration store. **Nothing in it changes:**

- strategy calculations
- the risk engine or the fixed backend `RiskPolicy` (0.5% of equity per trade, 2% daily, 1:2)
- execution permission (DISABLED), autonomy, or the shadow scheduler (OFF; the frontend still
  sends no scheduler POST)
- broker connectivity

Saved preferences are never read by the risk engine, strategies, scheduler or execution policy.
`tests/test_browser_redesign.py::test_saving_changes_no_enforced_policy_and_starts_nothing` checks
this.

**Preserved:**

- CSP (`script-src 'self'`, `style-src 'self'`); no inline handlers and no inline styles
- `esc()` on every interpolated value
- loopback/origin checks
- existing API contracts
- every page id as a route

## 2. Information architecture

There are eight primary destinations. The System Control Centre is Configuration → System &
Safeguards; it is not a ninth item.

| Destination | Pages (route id → heading) |
|---|---|
| Overview | `overview` → Overview |
| Market Analysis | `charts` → Chart, `markets` → Watchlist, `calendar` → Economic Calendar |
| Opportunities | `risk` → Current Candidate, `signals` → Decision Log |
| Positions | `positions` → Positions & Reconciliation, `account` → Account & Instruments |
| Trade History | `history` → Trade History |
| Strategies | `strategies` → Strategies (new) |
| Performance | `analytics` → Performance |
| Configuration | `configuration` → Trading Profile, `config-risk` → Risk Management, `config-sessions` → Trading Sessions, `config-management` → Trade Management, `config-restrictions` → Restrictions & Preferences, `control` → System & Safeguards, `evidence` → Costs & Evidence, `settings` → Workstation Preferences |

**Aliases:**

| Alias | Route |
|---|---|
| `rules` | `config-restrictions` |
| `news` | `calendar` |
| `market` | `charts` |
| `decisions`, `opportunities` | `risk` |
| `journal`, `trade-history` | `history` |
| `performance` | `analytics` |
| `system` | `control` |
| `workstation` | `settings` |
| `sessions` | `config-sessions` |

**Sidebar:**

- The sidebar collapses to icons. The choice is stored per browser under the localStorage key
  `johanna.sidebar.collapsed.v1`, which is a viewer convenience only.
- On a phone the sidebar is a drawer.

**Workspace tabs:**

- Multi-page destinations show workspace tabs.
- The tabs are links (`<a class="section-tab">`), not buttons, so the existing "no action
  controls" guards still hold.

## 3. Configuration store and API

**Storage:**

- File: `<data_dir>/trading_config.sqlite3`. It is separate from the journal and the preferences.
- Schema version 1.
- History is append-only: triggers refuse UPDATE and DELETE.
- The file is created on the first save only, never on a read.

**`GET /api/configuration` returns:**

- `saved`: version, `saved_at_utc` and the config.
- `active`: read from `RiskPolicy`.
- `fields`: one status per setting.
- `validation`.
- `sessions`: computed occurrences.
- `consecutive_loss`.

**`POST /api/configuration`:**

- Body: `{expected_version, config}`, sent as JSON only.
- An invalid configuration is refused whole with `400 invalid_configuration` and a list of
  `{field, message}`. Nothing is written.
- A stale `expected_version` returns `409 version_conflict` with `current_version`.

**Field statuses:**

| Status | Meaning |
|---|---|
| `enforced` | The backend enforces the value. |
| `matches_active` | The saved value equals the active policy. |
| `saved_not_active` | Saved, but the backend has no such rule. |
| `conflict` | The saved value differs from the enforced policy. Both values are shown and the policy is unchanged. |
| `unsupported` | Saved, but the analysis pipeline does not support it. |
| `awaiting_approval` | Defined, but enforcement is not yet approved. |
| `unconfigured` | No value is saved. |

**Validation (fail closed):**

| Field | Rule |
|---|---|
| Unknown keys | Refused |
| Setup timeframe | Lower than the direction timeframe |
| Confirmation timeframes | Lower than the setup timeframe |
| Risk per trade | In (0, 5] % |
| Minimum reward/risk | In [1, 10] |
| Aggregate open risk | In (0, 100] % and ≥ risk per trade |
| Maximum open positions | Integer 1–50 |
| Optional numbers | Bounded (see `OPTIONAL_NUMBERS`) |
| Optional text | At most 300 characters |

**Saving from the UI:**

- Saving needs an explicit confirmation dialog.
- Discard restores the saved version.
- When nothing is saved, the approved profile is offered as a fill-in. It is never applied
  automatically.

## 4. What the approved profile looks like against the active policy

| Setting | Requested (saved) | Active backend | Status |
|---|---|---|---|
| Direction timeframe | H4 | H1/H4/D1 analysed | supported |
| Setup timeframe | M15 | not analysed | Saved — Not Currently Supported |
| Confirmation | M5 or M1 | not analysed | Saved — Not Currently Supported |
| Risk per trade | 1% of balance | 0.5% of equity | Conflict (policy unchanged) |
| Minimum R:R | 1:2 | 1:2 | Matches active policy |
| Aggregate open risk | 5% | no such rule | Not yet active — awaiting approval |
| Max positions | 5 | no such rule | Not yet active — awaiting approval |
| Daily risk limit | — | 2% | Enforced |
| Consecutive-loss protection | enabled | not implemented | Not yet active — awaiting approval |

No M15, M5 or M1 analysis is requested or shown anywhere.

## 5. Consecutive-loss protection (display only)

**The rule:**

- After two consecutive losses, one further trade may be evaluated.
- If that third consecutive trade loses, new entries are blocked for the rest of the trading day.
- If that third trade wins, the count resets.
- Position size is never increased to recover losses.

**Definitions:**

- The trading day resets at 00:00 Africa/Johannesburg (SAST, UTC+2 all year).
- A loss is a completed trade with negative net realised P&L after costs.
- Break-even is not a loss.
- Unverified or incomplete outcomes never count.

**Current state:** the rule is implemented as a pure, tested function
(`consecutive_loss_state`), but it is not wired to any data. No broker-verified outcomes exist;
the manual Trade History is not broker-verified. As a result:

- The page shows "Not available — no verified outcomes" and "Not evaluated".
- Nothing is ever blocked or permitted from journal entries.

## 6. Trading sessions

**Definition:**

- London runs 08:00–17:00 Europe/London; New York runs 08:00–17:00 America/New_York.
- These are indicative windows, not exchange hours.

**How times are computed:**

- Occurrences are computed in Python with `zoneinfo` for the next 8 days, weekdays only.
- They are returned as UTC instants.
- The browser formats each instant with `Intl.DateTimeFormat` in an explicit IANA zone (local
  zone, UTC, Africa/Johannesburg). Nothing depends on the machine's time zone, and no offset is
  hard-coded.

**Daylight saving (2026):**

- UK clocks change on 29 March and 25 October; US clocks change on 8 March and 1 November.
- The London/New York overlap is 4 h normally and 5 h from 8 to 28 March and from 25 to 31
  October.
- Reference dates are covered in `tests/test_trading_config.py`.

**Holidays:**

- Only the configured broker closures (25 December and 1 January) are known.
- Other holidays (for example Good Friday) are not assumed.

**Countdowns:** one shared 1 s ticker updates them and makes no requests. Its clock is
`window.sessionClock`, which tests can replace.

**Enable flags:** each session's flag is a saved preference in the versioned configuration. It is
**never** a permission to trade.

## 7. Shared components

Defined in `web/modules/components.js` and `web/styles.css`:

- status chips with category glyphs; the taxonomy is OK / Attention / Inactive by design /
  Unavailable / Not checked, so colour is never the only signal
- cards
- metric tiles
- freshness stamps
- verdict cards: candidate / no trade / unavailable. NO_TRADE is presented as a valid decision.
- risk headroom, drawn as `<meter>` because the CSP forbids inline widths
- diagnostics expanders
- session cards
- saved-versus-active tags
- the strategy evidence side drawer
- the confirmation dialog

The palette is defined as tokens in `:root`. The interface uses Inter and tabular numerals.

## 8. Known limitations

- Saved preferences are not enforced anywhere (by design for this stage).
- The analysis pipeline does not support M15/M5/M1, so those preferences remain unsupported.
- Consecutive-loss protection is not active: no verified outcomes exist.
- Aggregate open-risk and position-count limits are not implemented in the risk engine.
- Session holidays beyond 25 December and 1 January are unknown.
- Strategy performance metrics are not recorded and are shown as such; none are invented.
- Optional preferences (Trade Management, Restrictions) have no defaults; they stay unconfigured
  until the user enters a value.

## 9. Public landing page and demonstration sign-in (added 2026-12-03)

Added by separate frontend work after this document was written; recorded here so the document matches the code.

**What it adds:**
- Public routes `#home` (the default when no hash is given), `#signin` and `#signup`, plus the in-page anchors `#features`, `#intelligence` and `#safeguards`. They are rendered into `#public-root` by `app.js`.
- The workspace routes now require a browser session flag (`sessionStorage` key `johanna.demo.session.v1`). Without it they redirect to `#signin`.
- A **Sign out** button in the top bar clears the flag and returns to `#home`.
- **Create account** only validates the form and says that registration is not enabled.

**Security limitation, stated plainly:**
- This is a **client-side demonstration gate, not authentication.**
- The accepted username and password are constants in `src/johanna/web/app.js`, a static asset the backend serves to any browser. The same values also appear in `tests/test_browser_smoke.py`, `tests/test_browser_redesign.py` and `scripts/capture_ui_review.py`.
- Anyone who can load the page can read them, set the session flag directly, or call the backend API, which is unchanged and still protected only by its loopback and origin checks.
- The password must not be one used anywhere else.
- **User decision (2026-12-03):** the demonstration sign-in and its credentials are knowingly retained for the current development and demonstration phase. Proper authentication is deferred to a future authorisation-system implementation. This is an acknowledged temporary limitation, not an open implementation task.
- Real authentication would need a backend-enforced mechanism. Nothing in this section enables trading or changes any safeguard.

**Correction made on 2026-12-03:** `enterWorkspace()` hid `#public-root` but left the sign-in page in the document, including a second `<main>` and the password input. It now also removes that content (`replaceChildren()`), so the workspace's `<main>` is the only one and no sign-in form remains behind it.

**Test helper:** `tests/test_browser_smoke.py::_load` now waits for the sign-in form, which `app.js` renders asynchronously, before filling it in.

**Test correction:** `tests/test_browser_trades.py::test_decision_can_be_linked_to_an_existing_trade` now reads the linked decision's own row (`tr[data-decision="<id>"]`) instead of the first row. The cause was the sign-in flow: it always lands on `#overview`, whose live analysis can journal a second, newer decision before the Decision Log opens, so the first row was that newer decision. The assertions themselves are unchanged: `NONE` before the link and `MANUALLY` after it, for that decision.
