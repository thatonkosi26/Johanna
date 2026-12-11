# Johanna — M15 Offline Design Pack (D-EV-2/-3/-5/-11/-17/-19, D11/D12)

**Prepared:** 2026-12-08 · **Extended:** 2026-12-09 (§9–§12) · **Type:** documentation and offline design only.
**Authority:** the 2026-12-08 directive allows M15 documentation and offline designs.
**Not authorised by this document:**
- MT5 access, exports or market-data collection;
- dataset registration or replay;
- out-of-sample claims;
- a maximum-holding rule or any M15 holding approval.

The six-request reproducibility result is **not** proof of coverage.

Each section states the decision it prepares, the current facts and a proposed design. It ends with the options you need to decide between. No option is chosen here.

Companion documents:
- `JOHANNA_M15_HOLDING_PERIOD_RESEARCH_SPECIFICATION.md` (estimand, censoring, reporting);
- `M15_HISTORICAL_DATA_AVAILABILITY_REPORT.md` (no local M15 dataset);
- `M15_REPRODUCIBILITY_CHECK_SPECIFICATION.md` (what the six-request check can and cannot show);
- `JOHANNA_EMPIRICAL_VALIDATION_PLAN.md` §4.5 (E-1…E-7) and §5.D.5 (SA-1…SA-6).

## 1. D-EV-2 — Data scope and export contract

**Facts:** no local M15 OHLC dataset exists for EURUSDc, GBPUSDc or USDJPYc. Broker history depth is unknown for all three instruments. The six-request check observed response patterns for six positions only. It cannot establish continuity, depth or completeness.

**Proposed offline data contract.** Applies to any future, separately approved export.

| Field | Requirement |
|---|---|
| Identity | Broker symbol exactly (`EURUSDc` etc.), server name, account type Standard Cent, timeframe `M15` |
| Provenance | Export tool and version, terminal build, export UTC time, operator, and the SHA-256 of the raw file before any conversion |
| Time | Server time zone recorded with its DST rule; conversion to UTC is deterministic and tested; bar-open convention stated |
| Columns | OHLC, tick volume, spread (points); no derived columns in the raw file |
| Validation (offline, existing inspector pattern) | Monotonic unique timestamps; OHLC consistency; closure-aware gap classification (weekend/holiday vs unexplained); no silent repair; per-instrument quality report |
| Isolation | Research store only, never `data/` or a production journal (existing `inside_protected_data` guard) |

**Options:**
- (a) EURUSDc M15 first, to measure depth, then extend;
- (b) all three instruments at once;
- (c) defer until the D15 cost route is settled.

## 2. D-EV-3 — M15 periods, warm-up and data freeze

**Facts:** the H1/H4/D1 periods are frozen in code: development 2019-01-01 → 2023-09-01, out-of-sample 2023-09-01 → 2026-11-01. Their formal acceptance is pending (Tracker D12). No M15 period exists.

**Proposed design:**
- Periods are fixed **after** depth is known and **before** any M15 result is computed.
- Warm-up equals the longest indicator or level lookback in closed candles. The EMA200 and the T5 lookback are the binding terms. Warm-up candles are never evaluated.
- One data-freeze UTC per instrument. Later bars are excluded.
- If depth allows, use the same calendar boundaries as H1. Otherwise use a proportional split recorded with its reason.

**Options:**
- (a) the same calendar boundaries;
- (b) a proportional split by available depth;
- (c) a rolling-origin design, development only, with one final out-of-sample window.

## 3. D-EV-5 — Opportunity-episode identity

**Facts:** the questions E-1…E-7 are unresolved. The coordinator duplicate key is per candle (`strategy_coordination.py`), and Phase 4 rounds prices to the tick.

**Proposed design, one choice per question for you to accept or replace:**

| Q | Proposed default | Reason |
|---|---|---|
| E-1 | Structure-reference price plus the candle time of its source swing or extreme | Price alone merges distinct swings at equal prices |
| E-2 | Both selected-level edges; strength excluded | Strength grows over time without changing the level |
| E-3 | Equality after rounding to the instrument tick | Same rounding as Phase 4; no tolerance to tune |
| E-4 | Any `not_qualified` or `not_evaluable` ends the episode; a market-closed gap does not | Data gaps must not join two opportunities |
| E-5 | A changed reference or edge starts a new episode | Keeps identity exact |
| E-6 | Confirmed: version changes and period boundaries always split episodes | Prevents leakage across periods |
| E-7 | Overlap is counted per episode pair that shares a key on any candle, and reported separately | Avoids double exposure counts |

## 4. D-EV-17 — Coordinator in the implementation fingerprint

**Fact (verified 2026-12-08):**
- `replay_registry.IMPLEMENTATION_SOURCES` = `replay/*.py`, `analysis/*.py`, `risk_engine.py`, `cost_evidence.py` and `replay_registry.py`.
- The coordinator is `src/johanna/strategy_coordination.py`, at package level and outside `analysis/`. It is therefore **not** covered.
- `analysis/strategy_params.py` is covered.

**Proposed design (not implemented):**
- add `"strategy_coordination.py"` to `IMPLEMENTATION_SOURCES`;
- record a separate `coordinator_sha256` in the experiment record;
- bump the identity version.

Effect: every existing registration's implementation fingerprint changes. No canonical registration exists today (D11 pending), so nothing registered is invalidated. Tests would assert that the coordinator file changes the fingerprint.

**Options:**
- (a) implement before any registration;
- (b) implement only before confirmatory registration (the plan's minimum).

## 5. D-EV-11 — Replay extension for TC2, BR1, RR3 and LS1

**Facts:** the replay engine runs trend continuation only. The holding-period specification §6 proposes an independent runner.

**Proposed design:**
- One independent position stream per strategy, instrument and period.
- Signals are computed on closed candles only, with next-bar-open entry.
- The existing stop/target rules: stop first when both are touched; gap through the stop fills at the open; no favourable gap fill.
- Censoring at period or data end, and on an unexplained gap while a position is open.
- Results go to isolated research storage.
- Phase 4 construction is reused unchanged.
- No time exit or maximum holding rule.
- Deterministic and prefix-invariant (C-8/C-9).

**Prerequisites:** D-EV-5 and D-EV-17. Then D-EV-19 for net figures.

## 6. D-EV-19 — Spread and execution-cost accounting

**Facts:** the questions SA-1…SA-6 are open. Production cost terms are empty (D15 outstanding). The 1.5-pip slippage is provisional. Bar spreads are LOW-grade observations.

**Proposed design:**
- **SA-1/SA-2:** ask = bid + the spread of the candle in which the fill occurs, converted with the instrument point. Exits use the exit candle's spread.
- **SA-3:** spread is embedded in the fills only. The calculator excludes spread.
- **SA-4:** a tested double-count guard.
- **SA-5:** slippage applies adversely to market-type fills (entry, stop) and not to target limit fills.
- **SA-6:** every component is tagged observed or assumed, and bar spreads are never presented as verified.
- Net results are reported only under named cost scenarios. They never feed `COST_TERMS`.

## 7. Tracker D11 / D12 — Registration stages and protocol acceptance

**Facts:**
- D11: the H1 registration/replay sequence is not M15 authority.
- D12: the baseline protocol's formal acceptance is pending.
- The registry enforces immutable registrations and a one-time out-of-sample claim.

**Proposed staging for M15** (each stage needs its own approval):
1. accept the M15 protocol, consisting of this pack plus the holding specification;
2. create the canonical registry;
3. register a development experiment;
4. run on development data;
5. register the out-of-sample experiment;
6. make one out-of-sample run.

H1 approvals never stand in for M15.

## 9. Dataset validation methodology (offline, for any future approved export)

Each check produces a per-instrument row in a validation report with the counts, the first offending timestamps and a verdict. No check repairs data.

| # | Check | Pass condition | Failure handling |
|---|---|---|---|
| V1 | Identity | File header/metadata names the exact broker symbol, the server and M15 | Refuse the file |
| V2 | Raw hash | SHA-256 of the raw file is recorded before any read | Required to register |
| V3 | Time conversion | Server→UTC conversion reproduces known DST transitions; a synthetic round-trip test passes | Refuse conversion |
| V4 | Ordering and uniqueness | Timestamps strictly increasing; no duplicates after conversion | Report; refuse if any duplicate |
| V5 | Grid alignment | Every bar opens on a 15-minute boundary in UTC | Report misaligned bars; refuse if any |
| V6 | OHLC consistency | low ≤ open, close ≤ high; all finite and positive | Report; refuse if any |
| V7 | Closure-aware gaps | Each gap classified as weekend, scheduled holiday (T0 session calendar) or **unexplained** | Unexplained gaps listed with durations; above a pre-registered threshold the period is not replay-ready |
| V8 | Spread column | Non-negative integer points; distribution summarised | LOW-grade observation only (SA-6) |
| V9 | Coverage | First/last bar and the share of expected bars present per calendar month | Reported. Coverage is **measured from the file**, never inferred from probe responses |
| V10 | Cross-check | Overlapping H1 aggregates of the M15 bars agree with the existing EURUSDc H1 c2 data within one point, where both exist | Disagreements reported; investigated before use |

## 10. Reproducibility requirements

- **Deterministic pipeline:** the same raw file and tool versions produce a byte-identical converted dataset and validation report. A test re-runs the conversion twice and compares hashes.
- **Recorded inputs:** raw-file SHA-256, converter version, the implementation fingerprint (`replay_registry.implementation_fingerprint`), time-zone database version, and the parameters of every check (thresholds).
- **Recorded outputs:** converted-dataset fingerprint (`dataset_fingerprint`), validation-report hash, and the evaluated-slice fingerprint per period.
- **Re-derivation:** an independent re-run from the raw file on another interpreter (3.11 and 3.13) must reproduce every recorded fingerprint before registration.
- **The six-request check is not reproducibility of coverage.** It shows only that six specific requests behaved the same when repeated (`M15_REPRODUCIBILITY_CHECK_SPECIFICATION.md`). It says nothing about the bars between them.

## 11. Evidence required per decision

| Decision | Evidence needed before it can be decided | Status |
|---|---|---|
| D-EV-2 | Your choice of instruments and order. An export authorisation (Tracker DATA) is separate | `PENDING_USER_DECISION` |
| D-EV-3 | Measured depth per instrument from a validated file (V9); then period boundaries and warm-up fixed before any result | `PENDING_USER_DECISION`; blocked by data |
| D-EV-5 | Your answers to E-1…E-7 (§3 proposes defaults) | `PENDING_USER_DECISION` |
| D-EV-11 | Approval of the replay-extension design (§5) as an implementation task; D-EV-5 and D-EV-17 first | `PENDING_USER_DECISION` |
| D-EV-17 | Approval to add the coordinator to `IMPLEMENTATION_SOURCES` (§4); no registration exists, so nothing is invalidated | `PENDING_USER_DECISION` |
| D-EV-19 | Your answers to SA-1…SA-6 (§6 proposes defaults) | `PENDING_USER_DECISION` |
| Tracker D11 | Stage-by-stage approvals (§7) | `PENDING` |
| Tracker D12 | Formal protocol acceptance (H1/H4/D1); M15 protocol acceptance separately | `PENDING` |

## 12. What remains unknown (stated so it is not assumed)

- Broker history depth for every instrument at M15 (U-1).
- The exact meaning of the bar spread on this server (U-3).
- Whether M15 coverage is continuous anywhere beyond the recent 2,000-bar samples.
- Any holding-duration distribution. No holding value or maximum-holding rule is proposed; the holding specification estimates distributions only, and only after D11/D12.

## 8. Explicit non-actions

- No MT5 call, export, conversion or registration was made for this pack.
- No maximum holding period, time exit or M15 holding value is proposed or approved.
- No replay statistic is to be converted into a cost term automatically. Any such use needs a separate D15/D16 decision.
