# Concurrent multi-pair analysis: hazard inspection and design

Date: 2026-12-09. Status: **design only. Not implemented.** Implementation is gated by the
RD-10 failure-isolation contract (criteria A1–A16) and by the Phase 7 reviews and UI/UX restructure,
as previously agreed. Nothing here has been independently reviewed.

## 1. Current behaviour (traced from code)

`DecisionCycle._run` (`intelligence/decision_cycle.py`):

```
rows = [self._member(m) for m in members]          # sequential, request order
cycle_id(rows) -> _exposure() -> calendar.snapshot() -> allocate(...)  # portfolio-wide
-> build_opportunity_set -> assess_calendar -> resolve -> idempotent replay -> journal
```

- `_member` covers, per instrument: analysis (T0–T6), the 4-strategy suite, the coordinator, and the Risk Engine when the coordinator authorises.
- A failure marks that member `incomplete` with a reason. It never raises out of the cycle.
- One cycle at a time is enforced by `DecisionCycle._lock` and `ControlService._scan_lock`, which uses a non-blocking acquire: a second request is refused, not queued.

## 2. Hazard inspection

| # | Shared resource | Finding | Hazard under concurrency | Mitigation in design |
|---|---|---|---|---|
| H1 | MT5 access (`live_market.py`) | Every bar and quote read goes through one runner per kind. The runner is a spawned worker process or a single session thread behind a lock. Admission is controlled: background work is never queued behind dashboard work. | Reads are **serialised by design** (the MetaTrader5 module is not thread-safe), so concurrency cannot parallelise data reads. More waiting callers lengthen each wait and can trigger the runner's timeout path. | Keep the single runner. Bound the pool to the member count (≤4). Treat a runner timeout as `incomplete` for that member only (already the behaviour). |
| H2 | `MarketAnalysisService` | Already single-flight per (symbol, timeframe) under `_lock`: concurrent requests for the same key join one computation. | Duplicate members joining one computation is correct. Concurrent members for different keys are independent. | Duplicates are already de-duplicated by the universe (RD-11). Joining keeps results identical. |
| H3 | Strategy suite and coordinator | Pure functions of the envelope. | None found. | None needed. |
| H4 | Risk Engine `assess` | Reads the account and costs. Account intelligence has its own lock and cache. | Per-member assessments could read **different account snapshots** within one cycle. | Keep the portfolio decision on the single `_exposure()` sample taken after all members finish, as today. Per-member RE results are lower-bounded again by `allocate`, which can only lower them. |
| H5 | Exposure, correlation, allocation | Run once, after members, in one thread. | None, if kept after the join. | **Must stay after the join.** Concurrency applies only to `_member`. |
| H6 | Journal (`decision_journal.py`, SQLite) | One `_record` per cycle, after resolution. | None, if writes stay single and after the join. | No journal writes inside members, so no schema change or migration is needed. |
| H7 | Determinism | `cycle_id(rows)` and ranking depend on row order. | Completion order varies between runs. | Rows are collected **by member index**, never by completion order (A-test: identical inputs give an identical `cycle_id` and ranking over repeated runs with randomised delays). |
| H8 | Python GIL | Strategy and analysis computation is CPU-bound Python. | Threads give little CPU parallelism. The gain is overlapping one member's computation with another's MT5 wait. | Measure before claiming a speed-up. Report the measured cycle time, not an assumed one. |
| H9 | Timeouts | Members can hang on MT5. | One slow member could hold the cycle. | Per-member deadline: when it is reached the member becomes `incomplete` ("analysis timed out"). It is never treated as zero exposure, and the cycle continues under RD-10 rules. |
| H10 | Scheduler | There is no scheduler (RD-12 locked). | — | The cycle remains explicit-request only. Concurrency does not add a background worker. |

## 3. Design (for implementation after the gates clear)

- Use a `concurrent.futures.ThreadPoolExecutor(max_workers=min(len(members), 4))` created per cycle and shut down when the cycle ends. It is standard library, so there is no new dependency.
- Submit `_member(m)` for each member. Collect results into `rows[index]`. Apply a per-member deadline (a configured constant; proposed 60 s, owner to confirm). A timeout or exception becomes `{"status": "incomplete", "reason": ...}` for that index only.
- Everything after the join is unchanged and single-threaded: `cycle_id`, `_exposure`, calendar, `allocate`, opportunity set, `resolve`, replay and journal.
- Limits are unchanged: 3 supported instruments and 4 members per cycle. Excluded instruments are reported with reasons (RD-11) and are never dropped silently.
- Feature flag: an internal constant `CONCURRENT_MEMBERS = False` until the owner approves enabling it. When it is off, behaviour is byte-identical to today.

## 4. RD-10 interaction

- **Today:** any incomplete member makes the cycle WAIT (`CYCLE_INCOMPLETE`).
- **RD-10 target:** instrument-level isolation with a conservative exposure bound for failed instruments, plus a portfolio-wide fail-closed rule when exposure cannot be bounded.

Concurrency must be implemented **after or together with** RD-10, so that the isolation rules, not the thread pool, decide what a failed member means. Concurrency alone changes no decision semantics.

## 5. Tests to add with the implementation

| Area | Test |
|---|---|
| Overlap | With two slow fake analyses, they overlap in time (concurrency happens). The single MT5 runner still sees serialised calls. |
| Isolation | One member raises or times out. Every other member's row is byte-identical to its row in a solo run. |
| Determinism | 50 runs with randomised fake delays give an identical `cycle_id`, ranking and final decision. |
| Fail-closed | Unavailable exposure means the portfolio fails closed. A timed-out member is never treated as zero exposure. |
| Duplicates and limits | Duplicates are joined or de-duplicated. A fifth member is excluded with a reason. Unsupported instruments are excluded with a reason. |
| Journal | Exactly one journal record per cycle, matching the sequential record for the same inputs. Idempotent replay still holds. |
| Lock | A second concurrent cycle request is still refused (`_scan_lock`). |
| Flag off | Output is identical to the sequential path. |
