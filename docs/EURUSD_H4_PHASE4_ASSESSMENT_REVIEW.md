# EURUSD H4 bearish candidate: Phase 4 assessment review

**Date:** 2026-11-20 · **Type:** read-only investigation
**Candidate source:** the supplied `output.json` (a T6 decision envelope). One narrowly scoped, read-only lookup in the production journal was explicitly approved by the user for this investigation (§7).

## 1. Verdict

**No Phase 4 assessment was found for this candidate. None was generated.**

- **Verified:** the production journal holds exactly one decision record matching this candidate, and **zero** risk-assessment records are linked to it.
- **Consequence:** there is no Phase 4 outcome to report. The candidate has no risk construction, no stop-loss, no sizing and no approval. It is an analytical classification only (`"actionable": false`).

## 2. Candidate identification

### 2.1 The candidate (from `output.json`)

| Field | Value |
|---|---|
| Symbol / broker symbol / timeframe | EURUSD / EURUSDc / H4 |
| `evaluated_at_utc` | 2026-11-20T08:29:03.688979Z |
| `as_of_utc` (market snapshot) | 2026-11-20T08:00:00Z |
| Last candle | 2026-11-20T04:00:00Z (window of 661 candles, from 2026-06-24T16:00:00Z) |
| `decision_version` | 2 |
| Outcome | `TRADE_CANDIDATE`, rule R7, `actionable: false` |
| Setup / direction | `trend_continuation`, bearish |
| Reasons | "trend_continuation (bearish): 6 of 6 required checks passed, no veto triggered"; "caution: trend_strength_extended" |
| Last close | 1.09837 |
| TC6 selected support | 1.09527–1.09552 (mid 1.095395), strength 2; distance 1.356 ATR (threshold 1.0); `opposing_level_check`: `opposing_level_valid` |
| ATR14 | 0.0021016 |
| Swings | H_last 1.10095, H_prev 1.10232, L_last 1.09552, L_prev 1.09527 |
| `inputs.snapshot_id` | 9a0ef8eadf23453a87697f54e3314011 |

The envelope contains no decision identifier.

### 2.2 How the match was established (exact linkage, not symbol/timeframe)

- **How decisions are journaled:** the journal (`src/johanna/decision_journal.py`) records a decision once per distinct analysis.
  - Its key is `analysis_fingerprint`, a SHA-256 over symbol, timeframe, `as_of_utc`, outcome, rule, direction, reasons, validation verdict and the market-condition states. It does **not** include `evaluated_at_utc`.
  - An identical re-evaluation of the same candle reuses the same decision record.
- **Candidate fingerprint:** computed **offline** from `output.json` with the production function `analysis_record` (no data access): `c21b3279885287b4a6a95618bee93085528265f26ace345e1cd84f7e19ebd446`.
- **Journal lookup:** the query for `symbol = EURUSD AND timeframe = H4 AND analysis_fingerprint = <above>` returned **exactly one** decision:

| Field | Journal value |
|---|---|
| Outcome / rule / direction | TRADE_CANDIDATE / R7 / SELL |
| `as_of_utc` | 2026-11-20T08:00:00Z |
| First captured | 2026-11-20T08:21:16.162052Z (evaluated), recorded 08:21:16.30Z |
| Capture source | `analysis_request` (an analysis request, **not** a risk request) |
| Stored evidence | the same window (661; 2026-06-24T16:00Z to 2026-11-20T04:00Z), verdict `accepted`, TC1–TC6 all `pass`, identical decision reasons |

- **Why the snapshot ID and time differ:** the journal row carries the **first** capture's snapshot ID and time (08:21:16). The supplied envelope is a later, identical re-evaluation (08:29:03, snapshot `9a0ef8…`).
  - This is the journal's designed deduplication: a re-evaluation updates the decision's observation count, not the record. *Interpretation:* the observation table was not read, because it was outside the approved two queries.
- **Level comparison not possible:** the journal stores only check outcomes, not price levels. The support level 1.095395 therefore cannot be compared against the journal, only against `output.json`.

## 3. Phase 4 outcome

**Verified:** the query `risk_assessment WHERE decision_id = <the matching decision>` returned **0 rows**.

Every item the brief asked for is therefore **unavailable**: none was produced, and none is zero.

| Item | Status |
|---|---|
| Assessment status / decision | Unavailable (no assessment) |
| Rejection stage and codes | Unavailable |
| Structural target, Phase 4 revalidation | Not performed |
| Target valid relative to executable entry | Not evaluated (no executable price was used) |
| Minimum structural strength (Phase 4) | Not evaluated by Phase 4. T6 recorded strength 2, which meets T6's `min_level_strength` of 2 |
| Stop-loss constructed | No |
| Net reward:risk ≥ 1:2 | Not evaluated |
| Costs known and evidenced | Not evaluated |
| Position sizing | Not calculated |
| Margin and account-level checks | Not evaluated |
| Daily risk limits | Not evaluated |
| Actionable proposal | **No** |

**Why none exists (verified from source):**
- Phase 4 assessments are journaled **only** by the risk-proposal request (`/api/risk/proposal` → `JohannaApplication.risk_proposal`). That request runs its own analysis and journals its assessment against the decision captured inside that same request.
- This decision was captured by an analysis request, and no risk request produced an assessment linked to it.
- The scheduler and shadow evaluation are not activated, so nothing assessed it automatically either.

## 4. Rejection analysis

**Not applicable:** there was no assessment, so there was no rejection, approval or UNVERIFIED result.

**Interpretation only, not a Phase 4 result.** If the unchanged Phase 4 were run on this candidate, the source and `output.json` indicate it would be rejected at **construction**, independently of costs:

| Quantity | Value | Basis |
|---|---|---|
| Entry (SELL) | the live **bid**; approximated here by the last close, 1.09837 | `risk_engine` uses the bid for SELL |
| Take-profit | 1.09552 (the high of the TC6 support zone) | `risk_engine.py:906` |
| Stop-loss | 1.10095 + 0.25 × 0.0021016 ≈ **1.10148** | above H_last plus the 0.25 ATR buffer |
| Reward distance | about **0.00285** | entry minus take-profit |
| Risk distance | about **0.00311** | stop-loss minus entry |
| Gross reward:risk | about **0.92** | required: ≥ 2.0 |

So a Phase 4 run would most likely give **REJECTED** for gross reward:risk below 1:2.
- With the far edge of the zone (1.09527), the ratio would still be only about 1.0.
- The real bid and spread would worsen this slightly, since the spread is included in the stop-side distance.
- This is an estimate from the analysis snapshot. It is not a verified Phase 4 outcome, and it does not replace one.

## 5. Candidate-to-risk consistency

- **Consistent with the intended separation:**
  - T6 qualified the candidate analytically: the structural support is on the correct side, strength 2 ≥ 2, and clearance 1.36 ATR ≥ 1.0.
  - T6 marks it `actionable: false`, and its note says "Analytical classification only… not … authorisation to trade."
  - Phase 4 is the only stage that constructs and approves trades, and it was not invoked for this decision. Nothing here implies approval.
- **Consistent with the P6.2b.8 shared structural-target contract:**
  - The envelope carries `opposing_level_check: {valid: true, code: "opposing_level_valid"}`. That field exists only in code with the P6.2b.8 contract, so **verified from the artifact**, the analysis that produced `output.json` ran decision version 2 with the contract.
  - This review does **not** assume which code the backend runs beyond what the artifact shows. Phase 4's independent revalidation cannot be confirmed for this candidate, because Phase 4 never ran on it.
- **Clearance is not a reward:risk guarantee:** this candidate illustrates the open research question RQ-TC-4 (`docs/JOHANNA_STRATEGY_RESEARCH_REGISTER.md`).
  - TC6 requires at least 1.0 ATR of clearance to the opposing level.
  - Phase 4's stop sits beyond the last swing plus a buffer, about 1.48 ATR from the close here.
  - A level only 1.36 ATR away therefore cannot meet the gross 1:2 requirement. *Interpretation:* this is observed, not a defect. The two safeguards are deliberately independent, and Phase 4 is the stage that would reject it.

## 6. Outstanding blockers

To an actionable decision (none of these should be weakened to make the candidate pass):

1. **No Phase 4 assessment exists.** A decision would need a risk-proposal request. Running one is outside this read-only brief.
2. **Reward:risk:** on the analysis snapshot, the structural target is too close relative to the structural stop (indicative gross about 0.92 against the required 2.0, §4).
3. **Costs unverified:**
   - production `COST_TERMS` is empty (`CostTerms()`), so commission, slippage and the holding period are not verified;
   - any Phase 4 result would be at best UNVERIFIED for net reward:risk, never APPROVED.
4. **No executable prices:** no live bid/ask, spread or tick data were used. The candle close is not an executable price.
5. **Account, margin and daily-risk data** were not evaluated: no fresh account read happened for this decision.
6. **Staleness:**
   - the candidate is tied to the H4 candle with `as_of` 08:00Z;
   - Phase 4 rejects analysis older than 60 s and quotes or account data older than 10 s;
   - any assessment must be re-run on fresh data, not on this envelope.
7. **Caution flag:** T6 recorded `trend_strength_extended` (ADX above 40).

## 7. Operational and safety confirmation

**Production data access (user-approved; read-only):**
- Exactly one database was opened: `data/trading_journal.sqlite3`.
  - It was opened **read-only** (SQLite URI `mode=ro`), with no writes, pragmas, migrations or maintenance.
  - Its path was taken from the source code (`DB_NAME`, default `data_dir`). The `data/` directory was not listed or traversed.
- The two approved queries were run, and query 1 was repeated once to read the stored TC6 evidence of the same record:
  1. the `decision` row(s) with this candidate's fingerprint, which returned 1;
  2. `risk_assessment` rows linked to that decision ID, which returned 0.
- No other table, record, file, key, backup, WAL or SHM content was read.

**Disclosure:** only statuses, check codes, timestamps and public market values are reported. Internal record IDs are omitted. No account identifiers, amounts, tickets, positions, credentials or HMAC values were accessed or disclosed.

**Not done:**
- **Backend:** no API request, restart, stop or other interaction.
- **Services:** the scheduler, monitoring, reconciliation, notifications and execution were not activated.
- **Broker:** no MT5 or broker access; no orders placed, modified or closed.
- **No change to** source code, tests, configuration or risk parameters.
- **No new candidate, assessment or backtest** was generated.

**Files read outside the repository:** only the supplied `C:\Users\…\Downloads\output.json`.

**Created:** this report. The Phase 4 numbers in §4 are an illustrative calculation, clearly labelled, not a Phase 4 run.
