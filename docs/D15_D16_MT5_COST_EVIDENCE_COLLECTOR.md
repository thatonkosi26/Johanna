# D15/D16: Exness Standard Cent MT5 cost-evidence collector and production cost gate

**Date:** 5 December 2026.

**Status (reconciled 5 December 2026):**

| | Authorised | Implemented | Tested (targeted) | Accepted | Production approval of real evidence |
|---|---|---|---|---|---|
| **D16** (integration) | Yes (user, 5 Dec) | Yes | Yes | **Pending your decision; recommended** (independent review, §10) | None: no registry approvals exist |
| **D15** (real evidence) | Yes (user, 5 Dec; read-only) | Partly: collector and one capture | Yes (collector) | **No:** real-evidence requirements unmet (§9) | None |

**Authorship:** Codex wrote the first collector version. Claude, in this session, made the Standard Cent / USC corrections, the capture, the D16 integration and the frontend changes, and did this review.

Neither D15 nor D16 is complete for production approval. Every live proposal stays UNVERIFIED until you record and approve real evidence.

## 1. Configuration

| Item | Expected | Verified how |
|---|---|---|
| Broker | Exness | Terminal company or account server must name Exness, otherwise capture is refused. The server name is read in memory only and never stored. |
| Account type | **Standard Cent**, not Standard and not a USD Standard account | **Indicated, not conclusive.** See §3. |
| Account currency | **USC** (US cents, 1 USD = 100 USC) | MT5 `account_info.currency` must be `USC`. Anything else is refused: USD, EUC, EUR or empty. |
| Platform | MetaTrader 5 | Attaches only to the already-running terminal, verified by `find_running_terminal`. |

This is Johanna's research configuration. It is not the user's separate live trading account. The collector reads specifications and quotes only. It never trades or reads history, and nothing it collects configures production.

## 2. Review of the Codex implementation (corrections by Claude)

**Retained (working and safe):**
- the running-terminal guard;
- the Exness identity check;
- the allowlisted account payload (no login, holder, balance, equity or server);
- forex classification;
- quote capture with quote age and STALE/INVALID/UNAVAILABLE states;
- bounded sampling (≤ 24 h);
- illustrative `order_calc_margin`;
- the JSON and long-form CSV outputs;
- `history_accessed: false` and `trading_functions_called: []`;
- every original test except the cent-currency refusal test, which is replaced. The kept tests now use the corrected Standard Cent / USC fixture (`EURUSDc`, 1,000 units, USC tick values).

**Corrected:**

| # | Codex behaviour | Problem | Correction |
|---|---|---|---|
| C1 | Refused every cent currency, including USC | Inverted the requirement. Johanna's configuration is Standard Cent / USC. | Requires USC. Refuses USD (Standard) and every other currency. |
| C2 | Commission record cited the **Standard** account page ("no commission") as pending evidence | Standard terms must never be borrowed for Standard Cent | Commission is `UNVERIFIED` with value `null`, citing the Standard Cent article as not retrieved (§5). The Standard page no longer appears anywhere. |
| C3 | Tick value unit "account/deposit currency … or unavailable"; margin with no unit | USC could be read as USD | Units are stated explicitly as USC. Margin has `margin_unit` (USC) and an explicit `margin_usd_equivalent` (USC ÷ 100, display only). |
| C4 | Account type was always `UNVERIFIED`, with no evidence recorded | No basis for a reviewer | Structured `account_type` result with indicators (§3). It is never asserted as conclusive. |
| C5 | Spreads taken from binary floats (e.g. `30.99999999999` points) | Inexact spread evidence | Bid, ask and point are quantised to the symbol's digits before subtraction. |
| C6 | No link to the production gate | No D16 reconciliation | Per-instrument production validation (§4), plus `costs.admission.records_from_capture` (§6). |

**Added tests (12 cases in 9 functions; the file now has 25 tests):**
- Standard Cent acceptance;
- Standard and other-currency rejection, 4 cases (replacing the cent-refusal test);
- fingerprint equality with the Risk Engine;
- contradicted cent unit;
- USC margin handling;
- Standard Cent commission;
- missing symbol or spec;
- identifiers never emitted;
- float quantisation.

Two original assertions changed. Both were justified by the requirement correction:
- the cent-currency refusal became Standard/USD rejection;
- commission `PENDING_REVIEW` became `UNVERIFIED`.

## 3. Account-type verification

MT5 has **no account-type field**. The collector records three independent indicators. Each comes from the connected account's own data:

1. `account_currency_usc`: MT5 reports USC.
2. `cent_unit_confirmed_by_tick_values`: each supported symbol's tick value is reconciled with tick size × contract size × 100, using Johanna's production parser `account_intelligence.evaluate_instrument`. This shows that one monetary unit is 1/100 USD, not 1 USD. A contradiction aborts the capture and retains nothing.
3. `cent_suffix_symbols_present`: EURUSDc, GBPUSDc and USDJPYc are offered.

When all three hold, the status is `INDICATED_NOT_CONCLUSIVE`, with `conclusive: false` and value `null`. As instructed, USC alone is not treated as proof.

**Conclusive verification needs one of these, supplied by you:**
- the account type as shown in your Exness Personal Area;
- official Exness confirmation.

Until then the `costs/` records carry `account_type: null`, and evidence stays **PENDING**.

## 4. Real capture: 5 December 2026, 11:15:20 UTC (read-only snapshot)

**Files** (research evidence, outside `data/`):
- `artifacts/mt5-cost-evidence/mt5-cost-evidence-20261205T111520Z.json`
- `artifacts/mt5-cost-evidence/mt5-cost-evidence-20261205T111520Z.csv`

An earlier capture from the same session, taken before the float-quantisation fix (C5), was deleted.

**Coverage:** 56 symbols discovered; 26 forex symbols captured (all with the `c` suffix); 30 non-forex excluded.

**Account:**
- currency USC (cent, 1 USD = 100 USC);
- leverage 1:2000;
- margin mode 2;
- MT5 trade mode `real`.

No identifier was stored. A scan of the JSON found no server name or login.

**Account-type result:** `INDICATED_NOT_CONCLUSIVE`, with all three indicators true.

**Johanna's supported instruments**, all `VALIDATED` by the production parser, with the tick-value check `consistent`:

| Field | EURUSDc | GBPUSDc | USDJPYc |
|---|---|---|---|
| Contract size (units per lot) | 1,000 | 1,000 | 1,000 |
| Digits / point | 5 / 0.00001 | 5 / 0.00001 | 3 / 0.001 |
| Tick size | 0.00001 | 0.00001 | 0.001 |
| Tick value (USC per tick per lot) | 1.0 | 1.0 | 0.6222 (JPY profit, converted by MT5 at the price) |
| Pip | 10 points | 10 points | 10 points |
| Volume min / step / max (lots) | 0.01 / 0.01 / 200 | 0.01 / 0.01 / 200 | 0.01 / 0.01 / 200 |
| Margin / profit currency | EUR / USD | GBP / USD | USD / JPY |
| Swap mode | points | points | points |
| Swap long / short (points per lot per rollover) | −5.8 / 0.0 | −1.6 / −1.0 | 0.0 / −14.7 |
| Triple-swap day | Wednesday | Wednesday | Wednesday |
| Last quote, bid / ask | 1.08273 / 1.08279 | 1.29875 / 1.29906 | 160.706 / 160.724 |
| Spread | 6 points (0.6 pip) | 31 points (3.1 pips) | 18 points (1.8 pips) |
| Quote time | Fri 4 Dec 21:58:56 UTC | 21:58:58 UTC | 21:58:57 UTC |
| Quote status | **STALE** (market closed) | **STALE** | **STALE** |
| Margin for 0.01 lot BUY at ask | 0.54 USC (0.0054 USD) | 0.65 USC | 0.50 USC |
| Broker-terms fingerprint | `sha256:56f2b9fd…` | `sha256:d016edd3…` | `sha256:cd09df41…` |

**Notes:**
- **Margin check by hand:** 0.01 × 1,000 × 1.08279 ÷ 2000 = 0.0054 USD = 0.54 USC. This agrees with MT5 and confirms that margin is returned in USC.
- **Spreads are single Friday-close ticks.** They are not typical trading costs. No spread record is created from stale quotes. A bounded sample (`--duration`) is needed during market hours.
- **Fingerprints** are computed exactly as the Risk Engine's live check computes them: `broker_terms_fingerprint(symbol, "USC", "cent", validated spec)`, verified by a test. A commission or slippage record carrying them can later be approved for that instrument only.

## 5. Commission and slippage

**Commission: UNVERIFIED.**
- MT5 symbol properties expose no commission rate.
- Account history was not read (not authorised).
- Both official sources return HTTP 403 to automated requests. Two attempts were made, on 5 December 2026:
  - Standard Cent account: https://get.exness.help/hc/en-us/articles/17537782786588-Standard-Cent-account
  - Account currencies: https://get.exness.help/hc/en-us/articles/360011677700-Trading-account-currencies
- **No value was taken from memory and no Standard-account value was used.**
- **To complete:** paste the dated, verbatim Standard Cent commission statement. It is then entered as a `costs.models.CommissionTerms` (BROKER_DOCUMENT, VERIFIED, account type "Standard Cent", USC) and admitted (§6).

**Slippage: UNVERIFIED.**
- No trades were placed and no execution history was read.
- A `SlippageAssumption` (explicitly documented estimation method) can be admitted as a labelled modelling assumption, if you approve one.
- Observed fills need separate authorisation and an approved bound method.

## 6. D16: the single production pathway

```
collector capture ──records_from_capture()──► costs/ InstrumentSpec + SpreadSample   (research only)
costs/ CommissionTerms | SlippageAssumption ──admit()──► cost_evidence.CostComponent  (PROVISIONAL)
    ──CostPolicyRegistry.record_evidence()──► journal tables cost_policy_record (v5/v6, append-only)
    ──your APPROVED decision, converted value typed back──► cost_policy_decision
    ──ProductionCostGate.snapshot()──► CostTerms ──► RiskInputs.costs ──► Risk Engine (re-checks everything)
```

**Single source of truth.** The registry already existed in the production v6 journal and was diagnostic only. It is now the Risk Engine's **only** cost source: `Application` passes `ProductionCostGate(cost_registry)` to `RiskService`. No parallel gate exists. `cost_evidence` and the engine's checks are unchanged:
- status;
- instrument scope;
- per-instrument broker-terms fingerprint;
- lot size;
- effective date;
- 30-day expiry;
- USD→USC and per-side→round-trip conversion.

**Never automatic.** The bridge (`costs/admission.py`, `admit`) only ever produces `PROVISIONAL` records. Only your registry decision approves, and the converted value must be typed back. Collector output never reaches the gate directly.

**Fail-closed gate.** These cases all give **no terms** for the affected costs, never zero, so proposals stay UNVERIFIED:
- journal unavailable;
- registry not installed or unreadable;
- recorded but unapproved;
- rejected, invalidated, superseded or expired;
- conflicting approvals for one cost (both are excluded and named);
- synthetic-labelled records (excluded unless a test opts in).

**No double counting.** These are refused at admission:
- spread (`SPREAD_LIVE_ONLY`): it is inside the price distances once;
- swap (`SWAP_LIVE_ONLY`): the live MT5 rate is authoritative;
- instrument specifications (`INSTRUMENT_LIVE_ONLY`);
- conversion rates (`CONVERSION_FIXED_RULE`).

**Other admission refusals:**
- statements as commission rates;
- notional or percentage commission conventions;
- estimated commission;
- non-Exness evidence, or evidence not for Standard Cent or USC;
- wrong symbols (e.g. `EURUSD`, `EURUSDm`);
- records with an end date;
- future-dated or unknown records.

**Units:**
- commission in USD or USC per lot of N units; N must equal the live contract size (1,000), or the result is LOT_SIZE_MISMATCH;
- slippage converted from price to points using the verified point;
- every amount the engine reports is USC.

**Provenance in every result.** `costs.terms.source` reports the source (`cost_policy_registry`), status, evidence class (`production`, `synthetic` or `none`), each approved component with its source, approval and expiry, and anything excluded.

**Independence.** Margin, risk, exposure and allocation failures remain visible, and still REJECT, when costs are missing. Allocation and other downstream components can only lower a result.

**Isolation preserved.** `tests/test_costs_integration.py` still passes: no production module imports `costs/`. The bridge lives inside `costs/`, and the gate uses only `cost_evidence` and `cost_policy`.

## 7. M15 holding value (unresolved; needs your approval)

**Why it is required.** `risk_engine._swap_cost` converts the live swap rate for the proposal's direction to USC per lot per rollover:
- `points` mode: rate × point ÷ tick size × tick value (loss).

What happens next depends on the sign of that amount:
- **zero or positive** (a credit): the swap cost is 0, a credit is never counted in favour, and no holding period is needed;
- **negative** (a cost): the engine needs an **approved** holding period for the proposal's timeframe, because it must bound how many rollovers the position can incur.

M15 is the only decision-eligible timeframe, and no M15 value exists, so every M15 proposal whose direction pays swap stays UNVERIFIED (`COST_SWAP_HOLDING_NOT_APPROVED`, cause `cost_evidence`).

**Why these directions.** The capture of 5 December gives these swap rates (points per lot per rollover). They are live and can change on any day, so the affected set is re-read on every evaluation, not fixed.

| Symbol | Long | Short | Needs a holding period |
|---|---|---|---|
| EURUSDc | −5.8 | 0.0 | long only |
| GBPUSDc | −1.6 | −1.0 | long and short |
| USDJPYc | 0.0 | −14.7 | short only |

**How the value affects the cost:**
- **Window:** [evaluation time, max(entry valid until, evaluation) + `max_hours`]. For M15, "entry valid until" is the candle's as-of time + 15 minutes.
- **Rollovers counted:** those inside the window at 17:00 New York, taking the larger count with the 22:00 London reading. Wednesday counts 3, and none fall on weekends.
- **Cost per lot:** |amount per rollover| × charge units. For EURUSDc long, one rollover costs 5.8 USC per lot (tick value 1 USC per point); on a Wednesday it costs 17.4 USC.

The effect is a step function, not proportional. Any value that keeps the window short of the next rollover gives 0 charges; one that crosses it gives 1 (or 3 on Wednesday). So for a short M15 value, the outcome depends mostly on the time of day.

**Is the 5–7.5 h range supported?** **No, not by an implementation assumption.** The earlier statement in this document has been corrected:
- **Where the figure came from:** arithmetic on the unapproved draft proposals in `cost_evidence.HOLDING_PROPOSALS`. These are H1 24 h, H4 120 h and D1 480 h (20–30 bars), labelled "provisional design proposal; not approved as production policy".
- **The strategies:** none of the four defines a holding horizon or a time stop.
- **The baseline protocol:** the baseline evaluation protocol fixes `max_holding_candles = None` (`docs/JOHANNA_BASELINE_EVALUATION_PROTOCOL.md`). Trades are held until the stop or the target. A 5–7.5 h value could therefore **understate** the swap of an M15 trade held longer, which is not conservative.
- **The evidence-based route:** the holding-duration distribution of M15 trades in replay, for example a high percentile. Producing it needs the replay approvals D11/D12. No value is proposed here.

**When it is missing:**
- swap for the paying directions stays unverified;
- net reward:risk is not established;
- sizing stays in bounds mode: the margin floor and ceiling are still evaluated, and checks needing the cost-inclusive volume are BLOCKED_BY_COSTS;
- the proposal stays **UNVERIFIED**;
- margin, risk, exposure and allocation failures still REJECT;
- directions with zero or credit swap are unaffected.

**Configuration or migration?** It needs a **journal migration**, not configuration.
- Since D16, holding periods reach the Risk Engine only from the cost-policy registry. A configuration value would be a second source of truth, and would bypass the typed-back approval and the 30-day expiry.
- The registry table `cost_policy_record` (v5 DDL, unchanged in production v6) restricts `timeframe` to H1/H4/D1 with a CHECK constraint. The test `test_review_an_m15_holding_cannot_be_stored_in_the_v6_registry` confirms that a temporary v6 journal refuses an M15 record.
- Storing an M15 value therefore needs a migration that rebuilds that table, preserving its append-only triggers and the decision foreign key. That migration was **not** written or run. It needs your M15 value and separate migration authorisation. The production journal stays at v6.

**Decisions reserved for you:**
1. the M15 value, or the method for deriving it (for example, from replay under D11/D12);
2. authorisation of the registry migration;
3. its approval in the registry, with the hours typed back.

## 8. Running the collector

Open the intended Exness Standard Cent account in MT5. The terminal must already be running and
connected. This command requests a four-hour bounded run, taking a quote pass immediately and
then at 15-minute intervals, for only the three supported broker symbols:

```powershell
.\.venv311\Scripts\python.exe scripts\collect_mt5_cost_evidence.py --terminal-path "C:\Program Files\MetaTrader 5\terminal64.exe"
.\.venv311\Scripts\python.exe scripts\collect_mt5_cost_evidence.py --duration 300 --interval 5   # bounded sample, market hours
.\.venv311\Scripts\python.exe scripts\collect_mt5_cost_evidence.py --symbols EURUSDc GBPUSDc USDJPYc --duration 14400 --interval 900 --terminal-path "C:\Program Files\MetaTrader 5\terminal64.exe" --output "artifacts\mt5-cost-evidence\session-1"
```

Replace `--terminal-path` with the full path of the already-running terminal. If exactly one MT5
terminal is running, the option may be omitted. `--symbols` accepts one or more exact supported
broker symbols. Johanna's pair parser and supported-symbol allowlist validate the names, then the
collector requires exact matches in MT5's `symbols_get()` result. Invalid, unsupported or
unavailable names stop collection; no suffix or alternate symbol is substituted. Omitting
`--symbols` preserves the prior behavior of capturing all available forex symbols.

Each quote pass is sequential across the requested symbols, so their timestamps can differ. A
pass can take long enough to extend beyond the nominal duration; duration is checked after the pass.
The requested 900-second interval is a delay between passes, not a wall-clock scheduler. Use a
separate `--output` directory for each market session. JSON and CSV filenames are collision-safe:
if a timestamp already exists, a numeric suffix is selected and existing files are preserved.
Both formats contain the tick timestamp, capture timestamp, bid, ask, price/point spread, quote age
and quote-quality status for each observation. Non-`OBSERVED` quotes remain recorded but are
excluded from valid spread summaries. A tick timestamp later than its capture timestamp is marked
`INVALID`; its original tick/capture timestamps and negative age remain in the evidence for audit,
and that quote cannot enter spread statistics.

**Calls made:**
- `initialize` (verified running path);
- `terminal_info`;
- `account_info` (allowlisted fields only);
- `symbols_get`;
- `symbol_info_tick`;
- `order_calc_margin` (a calculator, not an order);
- `shutdown`.

The collector never calls `order_send`, `order_check`, history functions or `symbol_select`. It never changes a terminal or account setting.

## 9. Remaining D15/D16 blockers

1. **Conclusive Standard Cent verification:** your Personal Area account type, or Exness confirmation.
2. **Standard Cent commission:** the verbatim, dated official statement, which can't be fetched automatically (HTTP 403).
3. **Slippage:** an approved assumption, or authorised execution observations.
4. **M15 holding value,** plus the registry migration needed to store it.
5. **Representative spreads:** a bounded capture in market hours. The current spreads are stale Friday-close ticks, research only.
6. **Your registry approvals** of each record. Nothing is approved automatically.
7. **No operator tool for recording and approving.** No API endpoint or script records or approves cost evidence. The only path is `CostPolicyRegistry.decide(actor="user", confirmed_value=…)` in Python, which is safe but not usable as an operator workflow. A small, separately authorised operator script (or dashboard flow) is needed before real evidence can be approved.

## 10. Independent D16 review (5 December 2026)

Reviewed by Claude against the D16 requirements, adversarially, because Claude wrote the integration. Everything below was verified by inspection and targeted tests, not taken from earlier reports.

| Requirement | Verified by | Result |
|---|---|---|
| One authoritative source | `application.py` passes `ProductionCostGate(cost_registry)` to the only `RiskService`. `COST_TERMS` is still empty. The shadow evaluation and decision cycle use the same `RiskService`. | PASS |
| No automatic promotion | `admit()` returns PROVISIONAL only. No API endpoint records or approves anything (grep). The registry refuses VERIFIED on entry. | PASS |
| Manual approval required | `decide(APPROVED)` needs `actor="user"` and the exact converted value typed back. A DB CHECK requires `confirmed_value`. | PASS |
| USC and USD cannot be confused | The broker-terms fingerprint pins account currency and unit kind, so USC evidence on a USD account gives BROKER_TERMS_CHANGED. USD→USC ×100 and per-side ×2 are recorded steps. The lot size must equal the live contract size. | PASS (new test) |
| Expired, missing, conflicting and synthetic evidence fail closed | Gate modes and registry states | PASS after fix R1 |
| No double counting of spread and swap | Admission refuses both. The engine reads spread once inside the prices and swap live. | PASS |
| Margin, risk, exposure and allocation independent | Cases 8–11 for all four strategies; engine logic unchanged | PASS |
| Frontend provenance and exclusions | Source, status and class row; gate block; excluded list with codes (new browser test) | PASS after fix R2 |
| Capture holds no sensitive data | Key and pattern scan: no login, holder, balance, equity or server. Long digit runs are hash fragments and article IDs. | PASS |

**Review findings, all fixed with regression tests:**
- **R1 (MEDIUM):** two separately approved holding periods for one timeframe silently resolved to the later record. Now both are excluded and named (`CONFLICTING_APPROVALS`), and `proposed_terms()` refuses to pick one either.
- **R2 (LOW):** the gate view omitted `lot_units`, so the frontend showed "per ? units".
- **R3 (documentation):** the 5–7.5 h M15 range was presented as if implementation-backed. Corrected in §7.
- **R4 (gap, not a defect):** no operator workflow exists for recording and approving evidence (§9 item 7).

**Recommendation:** accept D16 independently of D15. The integration meets every D16 requirement. Accepting it approves the pathway, not any cost value: live proposals stay UNVERIFIED until real evidence is recorded and you approve it.

