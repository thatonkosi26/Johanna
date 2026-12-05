# T3: session model and continuity classification

Date: 2026-11-12 · Claude Code (Opus 5.5) · Working tree only, **nothing committed** · Stopped
after T3 (T4–T10 not started)

## 1. Files changed

| File | Change |
|---|---|
| `src/johanna/analysis/sessions.py` | **New:** `SessionConfig` (validated), `EXNESS_T0_PROVISIONAL` (with per-rule evidence), `Closure`, `closures_overlapping()`, `is_scheduled_closed()`, `in_rollover_window()` |
| `src/johanna/analysis/continuity.py` | **New:** `analyse_continuity()`, classification constants, `TIMEFRAME_SECONDS` |
| `src/johanna/analysis/__init__.py` | Unchanged (from T2) |
| `docs/evidence/t0-exness-sessions/` | **New:** byte-identical copies (`report.json` SHA-256 `9ecff8aa…533e9b`) of the T0 `report.json`, `report.md` and `T0-findings.md`, preserving the evidence behind each rule; the temporary directory could be deleted |
| `tests/test_sessions_continuity.py` | **New:** 46 tests (§5) |

**Not changed:** existing source files (`live_market.py`, `api.py`, adapters, dashboard, chart),
T1 checks, T2 snapshots, collectors and `data/`. T3 is analysis-package code only and isn't
wired into any endpoint or the dashboard.

## 2. Session configuration and evidence

`EXNESS_T0_PROVISIONAL` (`name = "exness-t0-provisional-2026-11-12"`, `provisional = True`):

| Rule | Value (America/New_York) | Evidence (stored in the config and in `docs/evidence/t0-exness-sessions/`) |
|---|---|---|
| Weekly close | Friday 17:00 | Last M1 bar 16:59; M5 58 weekends, H1 141–255 weekends, 7 symbols |
| Weekly reopen | Sunday 17:05 | First M5/M1 bar 17:05 in most weeks |
| Reopen tolerance | 20 min | Later first bars seen up to 17:15, once 17:25 |
| Rollover window | gaps starting 17:00 ≤ t < 17:30 | Every intraday gap observed (M1 21 days × 7 pairs; M5 about 281 days × 3 pairs); 0 outside |
| Rollover maximum | 15 min | Longest observed: 15 min (EURUSD M1) |
| Holiday closures | 25 Dec, 1 Jan: eve 17:00 → day 17:05 | 2023-12-25 and 2024-01-01 (EURUSD), 2024-12-25, 2025-01-01, 2025-12-25, 2026-01-01 (7 pairs) |

**Not configured** (not observed): other holidays, early closes and special sessions. The
configuration is a frozen, validated object (zone, weekday ranges, non-negative tolerances,
rollover window order, valid holiday dates). Alternatives can be passed to every function, so
broker assumptions aren't hard-coded elsewhere.

## 3. Continuity classification rules

**Input:** candles of one symbol and one timeframe (`t` open times from a bars response),
optional `peers` (other symbols' open times on the same timeframe), and optional
`excluded_opens`.

**Required slots:** for each pair of consecutive candles, the slots between them are *missing*.
A slot is **required** when the schedule says the market was open during it, outside scheduled
closures and the 20-minute reopen tolerance after each closure.

**Each gap gets exactly one classification:**

| Classification | Rule |
|---|---|
| `configured_closure` | No required slot missing. `closure_kinds` ⊆ {`weekly`, `holiday`, `reopen_delay`}; `reopen_delay` means the first candle came after the last scheduled reopen the gap reaches, within tolerance. |
| `expected_no_tick` | **M1/M5 only:** the gap starts inside the rollover window and lasts ≤ 15 min (`possible_causes: ["daily_rollover_break"]`). |
| `analytical_exclusion` | The only missing required slots are open times the caller deliberately excluded (`excluded_opens`). A mechanism only: T3 doesn't decide what to exclude. |
| `market_wide_unverified` | Required slots missing here **and** in every informative peer. Not treated as a legitimate closure. |
| `symbol_missing` | Required slots missing here while at least one peer has candles in them |
| `unknown` | Required slots missing and no peer covers the gap period |

**Causes and certainty for unexplained gaps:**
- **M1/M5:** `possible_causes = ["no_tick_interval", "feed_interruption"]`. A quiet minute and a
  feed loss can't be told apart, and that stays true even with peer evidence (`certainty:
  "uncertain"`).
- **H1 and longer:** `["feed_interruption", "missing_history"]`; the expected-candle schedule
  decides what's required.

**Peer coverage:** a peer is *informative* only if its data spans the missing required slots.

**Per candle:** `gap_before` (the classification of the gap preceding it, or `null`) and `notes`:
- `first_in_window`: nothing is known about what came before;
- `sunday_partial_day`: an Exness Sunday D1 candle; noted, never altered or merged;
- `zero_tick_volume`.

**Window summary verdicts:**
- `unexplained_gaps`: any `symbol_missing` or `market_wide_unverified`.
- `unknown`: any `unknown` gap or input error.
- `no_unexplained_gaps_detected`: otherwise.

Never "continuous": the summary always states that the absence of detected gaps isn't proof of
continuous feed coverage. Adjacent candles and positive tick volume aren't treated as proof.

**Input errors are reported, not guessed:**
- missing, malformed or timezone-less timestamps;
- timestamps not aligned to the timeframe grid;
- duplicates;
- out-of-order timestamps.

The remaining candles are analysed sorted and de-duplicated, and the verdict becomes `unknown`.

**Sunday D1.**
- **Raw candles untouched:** nothing is modified, deleted or merged.
- **Raw D1 sequence:** Friday → Sunday has a Saturday gap, classified `configured_closure`; Sunday
  → Monday is adjacent.
- **Missing Sunday candle:** Friday → Monday leaves the Sunday slot (open from 17:05 New York)
  required, so it's `unknown`, never silently a closure.
- **Future exclusion supported:** when the future analysis layer excludes Sunday candles, it can
  pass them as `excluded_opens`. The step is then `analytical_exclusion`, not a data gap. The
  exclusion policy itself isn't implemented in T3.

## 4. Daylight saving

- **Defined in New York time:** every rule is a New York wall time.
- **Converted per date:** each date's boundaries go to UTC with `zoneinfo`
  (`datetime.combine(day, 17:00, tzinfo=America/New_York).astimezone(UTC)`).
- **US changes:** the UTC times move by an hour. For example, the Friday close is 21:00 UTC in
  US summer time and 22:00 UTC in winter.
- **Transition weekends:** on these the close and reopen fall in different offsets: the 2026
  fall-back closes Friday 21:00 UTC and reopens Sunday 22:05 UTC; the spring-forward closes
  22:00 UTC and reopens 21:05 UTC. Both match T0.
- **EU changes** don't affect the schedule (tested for 2025-10-26, 2026-03-29 and 2026-10-25).
- **No ambiguous times:** the boundaries (17:00 / 17:05) never fall in a DST gap or fold (02:00
  local), so no ambiguous or nonexistent local time arises.
- **No machine dependence:** the machine's timezone isn't used.

## 5. Tests added (`tests/test_sessions_continuity.py`, 46)

| Area | Tests |
|---|---|
| Weekly close and reopen, both US DST states | 10 boundary instants (Friday 20:59/21:00 EDT, 21:59/22:00 EST; Sunday 21:04/21:05, 22:04/22:05; weekday; Saturday) |
| US transition weekends and EU changes | 6 weekends (2025 and 2026 fall-back, 2026 spring-forward, 3 EU changes); plus a gap across the 2026 fall-back weekend; plus a missing first hour after the spring reopen |
| Reopen tolerance | First M1 candle at 21:24 (within: `reopen_delay`) vs 21:26 (outside: required slot missing) |
| Rollover | 7 cases: EST and EDT starts; 15 min allowed and 16 min not; starts at 17:29 (in) and 17:30 (out); a 16:00 New York start (out); not applied to H1; New York wall time |
| Holidays | Christmas (Thursday), New Year (Wednesday), Monday holiday (weekly + holiday, no false reopen delay); US Independence Day not assumed |
| Gaps outside closures | In-session H1 gap: `unknown`, never "continuous" |
| Market-wide vs symbol-specific | Simultaneous gap: `market_wide_unverified`; peer has data: `symbol_missing`; peer not spanning: `unknown` |
| No-tick vs unknown | M1 uncertainty reported with and without peer evidence |
| No silent continuity | 50 random in-session gap patterns: never `no_unexplained_gaps_detected` |
| H1, H4, D1 schedules | Full EST H1 week; EDT H4 week (missing Friday 20:00 H4 detected); D1 Friday/Sunday/Monday; Sunday note; missing Sunday; analytical exclusion; Christmas D1 candle expected |
| Inputs | Malformed, missing, timezone-less, misaligned, duplicate and out-of-order timestamps; unsupported timeframe |
| Determinism | 50 identical runs |
| Configuration | Values, evidence and validation; an alternative config changes the result |

**Bug the tests caught during development:** a Monday holiday was wrongly reported as a
"reopen delay" against the weekend's own reopen. Reopen delay is now judged against the last
scheduled reopen the gap reaches.

**Results:** `tests/test_sessions_continuity.py`: 46 passed (3.13, verbose run), and also within both full runs.

The `analysis` package import ban from T2 (`test_analysis_package_imports_no_broker_provider_or_network_code`)
covers both new modules automatically: no MT5, adapter, collector, live-market or network imports.

## 6. Full test results

| Command | Result |
|---|---|
| Baseline (end of T2) | 365 passed on 3.11 and 3.13 |
| `.venv311\Scripts\python.exe -m pytest -q -p no:cacheprovider -rs` (3.11.8) | **411 passed**, 0 skipped, 0 failed (includes the 50 browser tests) |
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -rs` (3.13.3) | **411 passed**, 0 skipped, 0 failed (includes the 50 browser tests) |
| Separate browser-only run, `tests/test_browser_smoke.py` (3.11.8), **first attempt** | **1 failed, 41 passed, 9 errors after 74 minutes** (normal duration about 3 minutes) |
| Same, **re-run** | **50 passed** in 175 s |

The increase is exactly the 46 new tests, and no existing test was modified.

**The stalled browser-only run.** It ran after both full suites had already passed all 50 browser
tests.
- **Duration:** it took 74 minutes instead of about 3. It ended close to 13:52 local time, when
  your Johanna backend was restarted (new process IDs at 13:52:24).
- **Cause unknown:** only the summary line was captured, not the failure details. A suspended or
  stalled machine or browser would be consistent with the duration, but that isn't confirmed.
- **Unrelated to T3 code:** T3 changes no browser-facing code, the tests use their own temporary
  backends, and an immediate re-run passed 50 of 50.

## 7. Ruff, formatting and JavaScript

| Command | Result |
|---|---|
| `python -m ruff check --no-cache .` | All checks passed |
| `python -m ruff format --check --no-cache .` | 82 files already formatted |
| `node --check src/johanna/web/app.js` (v23.9.0) | OK |

## 8. Existing functionality preserved

- **Additive only:** T3 adds modules and doesn't change any existing source file.
- **Endpoints and dashboard unchanged:** market-data endpoints, quotes, bars, snapshots, the chart,
  automatic refresh, zoom, pan, price-axis scaling and Go Live are unchanged.
- **Tests:** all existing tests, including the 50 browser tests, pass unchanged (§6).

## 9. Data and backend

- **`data/` contents unchanged:** SHA-256 hashes of all 11 readable files under `data/` are
  identical before and after T3, and the file count is still 12.
- **Two modification times changed, by your backend:** `data/johanna.lock` and
  `data/johanna.sqlite3` now show 13:52:26 instead of 12:19:54. That coincides exactly with your
  backend being restarted at 13:52:24. Johanna's startup rewrites its configuration snapshot and
  lock (known behaviour), and the database content hash is unchanged.
- **This wasn't T3:** T3 never opened `data/`, never touched the backend, and all its tests used
  temporary directories.
- **Your backend wasn't stopped or restarted by me.** Its processes were 35808/12788/31896
  (started 12:19) at the T3 baseline and are 44532/38208/30208 (started 13:52) now. That restart
  didn't come from T3: nothing in this work starts, stops or contacts your backend.

## 10. Limitations and assumptions

- **Provisional rules.** The configuration reflects the T0 sample only:
  - minute-level holiday evidence goes back only to October 2025;
  - other holidays, early closes or schedule changes would show up as unexplained gaps until the
    configuration is updated from new evidence;
  - the holiday rule assumes holiday closures mirror the daily 17:00 / 17:05 boundaries (T0
    showed this; it's not universal).
- **Peers are evidence, not proof.** `market_wide_unverified` deliberately isn't a closure.
  `symbol_missing` on M1/M5 can still be a genuine no-tick interval for that symbol.
- **No continuity proof.** As agreed, nothing here proves continuous feed coverage.
- **Reopen tolerance** applies after holiday closures too (T0 holiday reopens were 17:05–17:10).
- **Rollover detail:** the rule tests the gap's start and total duration. A gap starting at 17:29
  may extend to 17:44.
- **Fixed grid:** timeframes are fixed-length UTC grids (true for the Exness UTC server).
  Misaligned timestamps are reported as input errors rather than handled.
- **Not wired in.** T3 isn't wired into the API, the snapshot or the dashboard; that's for later
  approved stages (T4 and later).
- **Not validated live:** I haven't checked the classification against real Exness bars beyond
  the T0 sample, because T3 had no MT5 access by design.
- **Carried forward:**
  - **T1:** conflicting duplicates must make T4 reject the window; keep OHLC validity, timestamp
    ordering and continuity separate.
  - **T2:** the 30 s clock limit is redundant with the 2 s tick limit (same tick read), but the
    metadata and checks are kept.
  - **Live verification** of T1/T2 against the real terminal is still outstanding, and your
    backend still needs your permission to restart.

---

## 11. Update — Phase 2, Day 4 (2026-11-29): peer-aware continuity and `gap_unknown`

**States, kept distinct:**
- **IMPLEMENTED (source):** yes.
- **TESTED (offline, synthetic):** yes.
- **DEPLOYED:** no (the running backend predates Phase 1).
- **Empirically validated:** no.
- **Calendar or market coverage verified:** no.

### 11.1 Previous limitation (root cause)

The rules in §3 always supported peers. They were unreachable in production for two reasons:
- **No peers in the request path.** `MarketAnalysisService._compute` (`src/johanna/market_analysis.py`) called `evaluate_market_snapshot_with_validation(snapshot, analysed_at=…, parameters=…)` without `peers`, so `validate_window` → `analyse_continuity` received `peers=None`. Every unexplained gap was therefore `unknown`, and T4 reported `gap_unknown` (FAIL).
- **No peer validation.** `_peer_times` accepted raw open times: no closure, staleness, grid or time-bound checks.

The replay runner and the Day 3 HTF views also pass no peers. They are unchanged.

### 11.2 How peer evidence now reaches T3

1. **Pre-check.** `market_analysis._has_unexplained_gap` runs T3 without peers on the base snapshot's closed candles.
2. **Peer reads.** Only if a gap is `unknown` does `_compute` read one snapshot per peer: the other pairs of `PEER_UNIVERSE = ("EURUSD", "GBPUSD", "USDJPY")`. That is the configured universe, equal to `shadow_evaluation.PAIRS` (a test keeps them equal), using the same timeframe and count and the existing worker path.
   - **No gap:** no extra MT5 read, and the call into T6 is unchanged.
   - **A failed peer read** (any exception, including a deferred background read) makes that peer unusable. It never fails the analysis.
3. **One evaluation time.** `analysed_at` is read after the last snapshot returns, so base and peers are judged at the same instant.
4. **Independent validation.** Each peer goes through `continuity.peer_evidence` (below), and the records pass into the **unchanged** single pipeline `evaluate_market_snapshot_with_validation(..., peers=…)` → T4 → T3.

**The shadow scheduler path** was first left without peers (`analyse_background` uses `read_peers=False`). An earlier version that read peers there failed 8 tests in `tests/test_shadow_history_sync.py`. **The Day 4 remediation (§11.8) adds peers to that path**, on the final attempt of a window only. `analyse_background` itself still reads no peer.

### 11.3 Peer eligibility and validation (`continuity.peer_evidence`)

**A peer is rejected entirely (`usable: False`, reasons) when it is:**

| Reason code | Cause |
|---|---|
| `peer_unavailable` | No snapshot |
| `peer_is_evaluated_symbol` | The peer is the symbol being evaluated |
| `peer_identity_mismatch` | Another symbol's snapshot |
| `peer_timeframe_mismatch` | Another timeframe |
| `peer_snapshot_<state>` | Not T2 `live` at the shared `analysed_at`: stale, provisional, refused, or a conflicting duplicate |
| `peer_read_failed:<code>` | The read itself failed |

**For a usable peer:**
- **Data:** only candles that are `tick_observed`, `valid` with no issues, on the UTC grid, and closed by `analysed_at` count.
- **Unusable:** forming, `clock_only`, `unknown`, invalid or T1-rejected candles are neither data nor evidence of absence.
- **Future:** candles closing after `analysed_at` are dropped (`dropped_future`).
- **Off-grid:** off-grid timestamps (`peer_candle_timestamp_invalid`) are dropped. That includes non-UTC D1 days.

**A peer informs a gap only if** its data span the gap's required slots and **none of those slots is unusable** for it. Peer candles are never substituted for the evaluated symbol's candles. Only open times are compared.

### 11.4 Classification (unchanged rules) and the meaning of `gap_unknown`

| Evidence | T3 class | T4 code / severity | Effect |
|---|---|---|---|
| Calendar covers the gap (weekend, configured holiday, reopen within tolerance) | `configured_closure` | none | Not a gap |
| No informative peer | `unknown` | **`gap_unknown`, FAIL** | Window rejected → T6 R1 `NO_TRADE` → strategies `not_evaluable` → coordinator `NOT_EVALUABLE` |
| Informative peers all also missing | `market_wide_unverified` | `gap_market_wide_unverified`, PROVISIONAL | Window provisional → T6 R2 (diagnostic only); **never a closure** |
| At least one informative peer has data | `symbol_missing` | `gap_symbol_missing`, FAIL | Window rejected (R1) |

**Meaning of `gap_unknown`:** a required slot is missing, and the available evidence cannot establish whether it is a closure or a data problem. It is never treated as continuity, a closure, a valid indicator input, or any directional or neutral signal.

**Peers can only refine an unexplained gap; they can never make a window accepted.** Every non-closure gap now also records:
- `peer_status`: `none_supplied` / `none_valid` / `not_covering` / `informative`;
- `peers_rejected` (with reasons);
- `peers_not_informative`;
- `peer_agreement`: `consistent` / `conflicting`. Conflicting means one peer traded while another did not. The evaluated symbol is then still `symbol_missing` (FAIL); no continuity is inferred.

The T3 summary adds `peers_rejected`. These fields reach the analysis envelope inside the existing `window_validation.dimensions.continuity.reasons[*].gaps`, with no new envelope keys.

### 11.5 Weekends, holidays and sessions

**Supported:**
- the configured weekly closure (Friday 17:00 → Sunday 17:05 New York, through DST);
- configured holidays (25 Dec, 1 Jan);
- reopen tolerance and Sunday partial-session slots (required, so expected).

**Peers do not establish closures:**
- **unconfigured holidays** (for example Good Friday) are `unknown` without peers and `market_wide_unverified` with peers all missing, never `configured_closure`;
- **a missing candle adjacent to a holiday or weekend** is not absorbed by it.

**Not supported:**
- **instrument-specific sessions or holiday calendars:** one broker-wide calendar applies to all symbols. A peer that trades when another does not is recorded as a conflict;
- **non-UTC server clocks:** they fail closed, since off-grid candles are rejected.

### 11.6 Tests

**New module:** `tests/test_peer_continuity.py`, 45 tests:
- peer validation (10 groups);
- classification, including conflict, rejection, non-coverage, unusable slots, the original list form, and no single authoritative peer;
- weekends in summer and winter, Sunday reopen, Friday's last candle, Sunday partial slots;
- configured holiday, a missing candle next to a holiday, an unconfigured holiday, different peer availability on a holiday;
- non-UTC D1;
- temporal integrity: future peer data cannot change a result, prefix invariance;
- downstream: `gap_unknown` → R1/`not_evaluable`/`NOT_EVALUABLE`, market-wide → R2, symbol-specific → rejected, peers never accept a window;
- the request path: no gap means no peer read; peers are read and used; a failed peer read leaves `gap_unknown`; the peer universe matches;
- the first scheduled step (`analyse_background`) reads no peer. The scheduled path's peer step is tested separately (§11.8).

**Mutation checks (in memory):**

| Behaviour broken | Result |
|---|---|
| Accept stale peers | 3 failed |
| Accept incomplete candles | 6 failed |
| Ignore unusable gap candles | 1 failed |
| Allow future candles | 21 failed |
| No peer reads | 2 failed |

**Full suites (`<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs`):**
- **Run 1:** 3.13.3 had **8 failed** (`tests/test_shadow_history_sync.py`, caused by peer reads on the scheduler path), 3,584 passed, 1 skipped. The 3.11.8 run was stopped partway after the regression was found. Both logs are kept.
- **After the fix, 3.13.3:** 3,592 passed, **1 failed**, 1 skipped (POSIX chmod), 1,313.6 s, exit 1.
- **After the fix, 3.11.8:** 3,592 passed, **1 failed**, 1 skipped, 1,281.0 s, exit 1.
- **Both failures** are `tests/test_browser_overlay_phase2.py::test_unmappable_ema_points_are_suppressed_and_reported`: a page-heading timeout whose captured cause is the known Edge `net::ERR_NO_BUFFER_SPACE` (`panels.js` on 3.13, `risk.js` on 3.11). Not retried.

**Contract test updates in `tests/test_market_analysis.py`, made deliberately and exactly:**
- `test_api_valid_requests_return_the_envelope` now states the exact reads. H1 makes 1; the H4/D1 fixture windows, which contain an unexplained gap, make base + GBPUSD + USDJPY.
- The import allowlist now includes `johanna.analysis.continuity`.

### 11.7 Limitations and dependencies

- **Market coverage unverified:** peer behaviour is shown on synthetic data only. Real peer history and broker calendars were not inspected (no MT5 or `data/` access).
- **Calendar incomplete:** only two holidays are configured. Any other closure is at best `market_wide_unverified`.
- **Extra reads:** an analysis with an unexplained gap costs two extra MT5 bars reads. Base snapshot age is still judged at the shared `analysed_at`, so slow peer reads can make the base snapshot stale. That fails closed.
- **Replay and HTF views:** both still pass no peers. They need peer datasets or a decision.
- **Instrument sessions:** instrument-specific session calendars are not modelled.
- **Scheduled path:** superseded by §11.8, which adds peers on the final attempt only.

## 11.8 Remediation — Phase 2, Day 4 (2026-11-30): peers on the scheduled shadow path

**States, kept distinct:**
- **IMPLEMENTED (source):** yes.
- **TESTED (offline, synthetic):** yes.
- **DEPLOYED:** no.
- **Empirically validated:** no.
- **OPERATIONALLY ACTIVE:** no. The shadow scheduler stays OFF and was not started; execution stays DISABLED.

### 11.8.1 Why the first attempt was disabled (root cause)

Reading peers inside `analyse_background` on every attempt broke the P6.1.1 history-sync contract in two ways.

1. **Retries were lost or mislabelled.** E1 uses T3's peer-refined class. So a gap that peers refine changes the T4 FAIL codes that `history_sync_retryable` keys on:
   - **Peers have the slot:** the codes become `gap_symbol_missing` + `closed_history_gap`. That is not history-sync-only, so the window completed rejected at once (`not_retried_mixed`) instead of being retried with a fresh base read. Yet a lagging history on the evaluated symbol is exactly what P6.1.1 retries for.
   - **Peers also lack it:** the window became PROVISIONAL, was not retried, and was labelled `recovered`.
2. **Contention was hidden.** A peer read that was deferred (`background_deferred`) or failed (`timeout`, `worker_failed`, `mt5_busy`) was swallowed as an unusable peer. The attempt then completed instead of taking the existing `mt5_worker_busy` retry or the `FAILURE_PAUSE` backoff.

The 8 failures of the first run were these effects. Their fake broker also ignored the symbol, so peer reads consumed the evaluated symbol's script.

### 11.8.2 Decision: peers on the final attempt only

- **Retried attempts read no peer.** An attempt that will be retried for history sync is retried exactly as before: same codes, same schedule, a fresh base read. Peers cannot make a window accepted, so on a retried attempt they would only spend MT5 reads.
- **Only a completing attempt with `gap_unknown` reads peers.** The scheduler calls `MarketAnalysisService.analyse_background_with_peers(symbol, timeframe, snapshot)` once (`ShadowEvaluationService._with_peers`). That covers the last retry, no time to retry, and mixed rejections.
  - It re-evaluates **the same base snapshot**, with no new base read, through the unchanged pipeline (`peer_evidence` → T4 → T3/E1 → T5/T6 → strategies).
  - It reads each other pair of `PEER_UNIVERSE` at most once, inside the attempt's `background_reads()`.
  - It reads nothing when the calendar explains every gap. The pre-check is the same `_has_unexplained_gap`.
- **One evaluation time.** `analysed_at` is read after the last peer read. The base snapshot's age therefore includes the peer reads: T2 refuses a base that slow reads made older than 5 s (`snapshot_refused`, R1).
- **Invariant.** If the refined envelope were accepted or a `TRADE_CANDIDATE`, the window ends `FAILED` / `evaluation_error` and nothing is recorded. This cannot happen through the pipeline, and is checked anyway.

### 11.8.3 Read pacing and contention (unchanged)

- **Unchanged constants:** `DATA_RETRY`, `CONTENTION_RETRY`, `FAILURE_PAUSE`, the deadlines, `HISTORY_SYNC_CODES` and background admission (idle and quiet only, never queued). A test pins them.
- **Base reads per window:** identical to the pre-Day-4 schedule, which a test asserts exactly.
- **Peer reads:** at most 2 per completing attempt with an unexplained gap, and none otherwise.
- **Failed peer reads:**
  - **Deferral or worker failure** (`PEER_CONTENTION_CODES` = `background_deferred` plus the scheduler's worker-failure codes): it propagates. The attempt takes the existing `mt5_worker_busy` retry (5 s, or `SKIPPED` at the deadline) or `worker_backoff` (`FAILURE_PAUSE`). No further peer is read in that attempt, and the next attempt re-reads the base.
  - **Any other failure:** that peer is unusable (`peer_read_failed:<code>`). The gap stays `gap_unknown` and the window is rejected (fail closed).
- **Dashboard path unchanged:** it never propagates a peer failure.

### 11.8.4 Exact behaviour when peer evidence is unavailable

| Peer evidence on the final attempt | T4 / T6 | `T4.history_sync` outcome |
|---|---|---|
| None usable (failed read, stale, incomplete, invalid, wrong identity) | `gap_unknown` FAIL → R1 | `retries_exhausted` / `deadline_no_retry` (unchanged) |
| An informative peer has the slot | `gap_symbol_missing` FAIL → R1 | `retries_exhausted` / `deadline_no_retry` (codes show `gap_symbol_missing`) |
| Every informative peer lacks it | market-wide PROVISIONAL → R2 (never a candidate) | **new** `market_wide_unverified` (SKIPPED, never `recovered`) |
| Deferred / failed peer read | none (attempt not completed) | `mt5_worker_busy` / `worker_backoff` retry or SKIPPED |

**Diagnostics added:**
- `T4.history_slots` now also records the exact slots of a `gap_symbol_missing` reason.
- `diagnostics()["history_sync"]["provisional_market_wide_unverified"]` counts market-wide outcomes (additive key).
- The dashboard text is unchanged.

### 11.8.5 Tests

**Fixture correction in `tests/test_shadow_history_sync.py`.** The fake `Broker` now separates peer reads, so every existing assertion is unchanged:
- **Evaluated symbol:** `reads` still counts EURUSD reads only.
- **Peers:** each peer has its own script, and its reads go into `peer_reads`, recording the symbol, time and background flag.

**Assertions added to 4 tests** (none removed or loosened):
- no peer read during retries;
- each peer read exactly once on the final attempt, as background reads;
- the final verdict is `gap_symbol_missing`.

**New module `tests/test_shadow_peer_continuity.py`, 27 tests:**
- **Pacing:** pacing constants; the exact base-read schedule with peers only at the end.
- **When peers are read:** none for a calendar-explained window (four weekends) or a recovered retry; a mixed rejection completing at once.
- **Final verdicts:** `gap_symbol_missing`; market-wide (provisional, R2, never recovered, diagnostics counter); conflicting peers.
- **Contention:**
  - a deferred peer read is retried with a fresh base read;
  - a deferral at the deadline is SKIPPED;
  - a worker failure takes the backoff;
  - other failures leave `gap_unknown`.
- **Fail-closed guards:** slow peer reads leave the stale base refused; the invariant guard.
- **Scenarios on the scheduled API:** summer and winter weekends and Christmas read nothing; a missing Sunday reopen candle; an unconfigured holiday (Good Friday) is market-wide at best; differing peer sessions conflict.
- **Peer evidence and paths:**
  - stale, incomplete and invalid peers are rejected with their exact reasons;
  - peers are judged at the one time read after the peer reads;
  - contention propagates on the scheduled path, while the dashboard is unchanged;
  - the snapshot key is checked;
  - no new envelope keys and no HTF import.
- **Strategies:** the four strategies stay `not_evaluable` with no direction (`NOT_EVALUABLE`) on every refined verdict.

**Mutation checks (in memory, run against the two shadow test modules):**

| Behaviour broken | Result |
|---|---|
| Peers read on every attempt | 16 failed |
| Contention swallowed on peer reads | 5 failed |
| Invariant guard removed | 4 failed |
| Market-wide labelled `recovered` | 1 failed |
| Scheduler never reads peers | 13 failed |
| Evaluation time taken before the peer reads | 2 failed |

**Focused suites:** 26 modules (peer, market analysis, all shadow, sessions/continuity, window, recency, HTF, decision journal and strategy tests) gave **1,111 passed** on 3.13.3.

**Full suites** (`<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfEs`, run once each, nothing retried). The `src/` and `tests/` hashes (278 files) were identical before and after.

| Python | Collected | Passed | Failed | Errors | Skipped | Time | Exit |
|---|---|---|---|---|---|---|---|
| 3.11.8 | 3,621 | **3,620** | 0 | 0 | 1 (POSIX chmod) | 1,182.4 s | 0 |
| 3.13.3 | 3,621 | 3,613 | 2 | 6 (5 setup, 1 teardown) | 1 (POSIX chmod) | 50,501 s (14 h 02 min elapsed) | 1 |

**The 3.13.3 run is not a clean verification.** It took 14 hours of elapsed time against a normal ~22 min, and stalled for long periods. That suggests the host was suspended during the run, though this was not verified. All 8 problems are browser-harness failures in modules this change does not touch:
- `test_browser_smoke.py::test_quotes_failing_before_any_success_show_unavailable_without_prices`: the known Edge `net::ERR_NO_BUFFER_SPACE` (`trades.js`), captured by the harness diagnostic.
- `test_browser_l1_dashboard.py::test_b_e1_recency_rejection_is_unavailable_never_current`: `ConnectionError: WebSocket closed`. The Edge DevTools connection was lost.
- **Five more tests in the same module** could not set up, with `ConnectionAbortedError [WinError 10053]` and an Edge relaunch that timed out after 10 s (`subprocess.TimeoutExpired`):
  - `test_c_recovery_from_e1_rejection_to_the_accepted_capture`;
  - `test_c_recovery_also_on_the_overview_panel`;
  - `test_d_accepted_capture_becomes_outdated_when_expired`;
  - `test_d_accepted_capture_becomes_outdated_when_the_chart_is_not_live`;
  - `test_d_unaligned_capture_is_outdated_not_current`, which also had a teardown error.

The same code passed every test on 3.11.8.

**Fresh 3.13.3 run** (requested by the user and disclosed, not a silent retry; 18:13:03 → 18:34:48 UTC):

| Collected | Passed | Failed | Skipped | Time | Exit |
|---|---|---|---|---|---|
| 3,621 | 3,619 | **1** | 1 (POSIX chmod) | 1,297.8 s | 1 |

- **The one failure** is `tests/test_browser_analysis.py::test_r1_and_r2_are_never_current[R1_history-unavailable]`: the page heading timed out, and the harness captured `net::ERR_NO_BUFFER_SPACE` on `components.js`. That is the known Edge intermittent, not an application regression.
- **Integrity:** `src/` and `tests/` were unchanged (278 files, the same hashes as the earlier runs).

### 11.8.6 Remaining limitations

- **Not validated on real data:** synthetic data only; no MT5 or real peer history.
- **Earlier attempts use no peers:** a window that recovers on a retry never needed peers. A window that never completes (SKIPPED) records no peer-refined verdict.
- **Peer reads add worker contention** at most twice per completing gap attempt. Their effect on SKIPPED rates under real dashboard load is unmeasured.
- **Replay and HTF views:** still no peers.
- **Instrument sessions:** instrument-specific sessions are not modelled.
