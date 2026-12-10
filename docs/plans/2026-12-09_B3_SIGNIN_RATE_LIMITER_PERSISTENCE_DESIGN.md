# B-3 — Sign-in rate limiter persistence: investigation and design

**Status:** DESIGN. Implementation is within existing authorisation only because it adds no
dependency, no table and no migration (see §4). Requires independent security review (R-2).
**Register:** `JOHANNA_MASTER_PROGRAMME_REGISTER.md` B-3.

## 1. Current behaviour (verified in `backend/auth/service.py`)

- `RateLimiter`: sliding-window failure counter, in memory, guarded by a lock.
- Sign-in keys: `user:<lower-cased name>` and `ip:<remote>`. 5 failures in 15 minutes on either
  key blocks further attempts (HTTP 429 with a retry time). A successful sign-in resets both keys.
- Setup keys: `setup:<remote>`, same limits.
- **Every failed sign-in is already persisted** in the accounts store's append-only, hash-chained
  `audit` table: `action = 'LOGIN_FAILED'`, `detail = {"reason", "remote"}`, `target_username`
  set when the account exists. Successful sign-ins are audited too.
- Limitation: a backend restart clears the window, so an attacker who can force a restart gets a
  fresh 5 attempts.

## 2. Threat assessment

| Factor | Assessment |
|---|---|
| Exposure | The server binds to loopback only (`_LOOPBACK_HOSTS`); `remote` is effectively always `127.0.0.1`, so the IP key is one shared key |
| Who can restart the backend | Someone with local access to the machine, who already holds far stronger powers (process, files) |
| Password hashing | scrypt at production parameters: each guess is expensive regardless of the limiter |
| Lock-out risk | Already present today for the window's length; persistence would carry an existing lock-out across a restart, never lengthen it |

**Conclusion:** the residual risk is low. Persistence is a hardening improvement, not a fix for an
exploitable weakness.

## 3. Options

| Option | Change | Migration / dependency | Verdict |
|---|---|---|---|
| A. Keep in memory | None | None | Acceptable; document the limitation |
| **B. Replay from the existing audit at start-up** | On `AuthService` construction, read `LOGIN_FAILED` and successful sign-in events within the last window and rebuild the limiter's queues in order | **None:** reads an existing table | **Recommended** |
| C. New `login_attempts` table | Write every attempt to a dedicated table | Accounts-store schema change (`SCHEMA_VERSION` 1 → 2) | Not needed; would require approval as a persistent-state migration |

## 4. Design of option B

1. New method `RateLimiter.seed(events)` taking `(at, keys, kind)` tuples sorted by time, where
   `kind` is `failure` or `reset`; it applies them with the existing prune rules.
2. `AuthService.__init__` reads, inside one read transaction, audit rows with
   `action IN ('LOGIN_FAILED', 'LOGIN_SUCCEEDED')` and `at >= now - window`.
3. Keys rebuilt per row: `ip:<detail.remote>` always; for `LOGIN_FAILED`,
   `user:<target_username lower-cased>` when a target is recorded; for `LOGIN_SUCCEEDED`,
   `user:<actor_username lower-cased>` (a reset). Failures for unknown usernames carry no name, so only the IP key is
   restored for them. This is conservative: it never invents a key.
4. Malformed rows (bad JSON, missing `remote`, unparsable time) are skipped and counted; a
   warning is logged with the count only, never the content.
5. Setup-code failures are not audited today, so the `setup:` key stays in memory only. This is
   acceptable because setup exists only until the first administrator is created.
6. Fail-safe direction: if the audit read fails, start with an empty limiter (today's behaviour)
   and log a warning. Sign-in itself must not be blocked by a seeding failure.

## 5. Tests

- Five failures, restart (new `AuthService` on the same store), sixth attempt → 429.
- Failures older than the window are ignored after a restart.
- A success after failures resets both keys across a restart.
- An unknown-username failure restores only the IP key.
- A corrupt audit row is skipped; seeding continues.
- A failing audit read leaves sign-in working.

## 6. Decision

No owner decision needed for option B (no dependency, no migration, no change to stored data).
Option C would need approval.
