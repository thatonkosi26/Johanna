# Johanna — Transaction Cost Evidence Module (research, inert)

**Status (2026-11-21):** **IMPLEMENTED AND TESTED on synthetic data only; INACTIVE.** No real broker evidence exists in it. It is not used by trading, risk, the application or replay, and production `COST_TERMS` is unchanged (empty). Nothing in this module has been validated against real broker fills or account statements.

Every number in this document is a **synthetic example, not a broker fact**.

## 1. Architecture

Package `src/johanna/costs/`:

| Module | Responsibility |
|---|---|
| `models.py` | Evidence records with provenance; statuses; units; instrument specifications. Decimal only; timezone-aware times |
| `validation.py` | `assess` (effective status at a time), `select` (choice, conflicts, combination of samples), quality grades |
| `spread.py` | Spread distributions, percentiles, session and hour groups, widening, estimates, leg cost |
| `commission.py` | Per-leg commission for six charging conventions |
| `swap.py` | Rollover units (reusing `cost_evidence.rollover_charges`) and amount per rollover |
| `slippage.py` | Slippage statistics and estimates from real fills only |
| `conversion.py` | Timestamp-aware currency conversion with explicit rate side; rounding |
| `calculator.py` | Complete or partial trade cost with strict fail-closed rules |
| `repository.py` | Immutable, content-addressed, file-based store (raw evidence and derived results kept apart) |
| `reporting.py` | Per-instrument evidence report and status |
| `research.py` | Opt-in, read-only cost view of replay results |

**Layers, kept separate:**
- **raw evidence:** records, stored as given;
- **validated evidence:** `assess` / `select`, derived at a stated time;
- **assumptions:** `ESTIMATED` records, never stronger than estimates;
- **calculations:** `CostEstimate`;
- **research outputs:** reports and the replay view.

There is no execution path anywhere in the module.

**Relation to the existing code:**
- `cost_evidence.py` / `cost_policy.py` remain the **production** gate for the risk engine. They cover commission and slippage for the Exness Cent scope, and `COST_TERMS` is empty. This module does not replace or modify them.
- This module reuses `cost_evidence.rollover_charges` for the rollover schedule, so the broker swap timing is defined in one place.
- Replay `CostAssumptions` (price-unit experiment assumptions) are untouched.
- Any future bridge between this module and either system is a separate, approval-gated decision.

## 2. Evidence model

Every record carries a `Provenance`:
- category, declared status and source type;
- source reference and collection method;
- exact broker, broker symbol (suffix preserved, e.g. `EURUSDc`) and price family (`EURUSD`) as separate fields;
- observed time and effective period;
- optional server, account type and account currency (never assumed);
- timestamp basis;
- estimation method (mandatory for estimates);
- notes and limitations.

The evidence ID is a content address (`ev-` + 32 hex characters of SHA-256 over the canonical record).

| Record | Category | Allowed declared status |
|---|---|---|
| `InstrumentSpec` | INSTRUMENT | VERIFIED (never estimated, never substituted) |
| `SpreadSample` (bid/ask quotes, or MT5 bar `SPREAD` points) | SPREAD | OBSERVED |
| `SpreadAssumption` | SPREAD | ESTIMATED |
| `CommissionTerms` | COMMISSION | VERIFIED, ESTIMATED, UNKNOWN |
| `SwapTerms` (published or estimated rates) | SWAP | VERIFIED, ESTIMATED, UNKNOWN |
| `SwapCharge` (booked on a statement, per trade) | SWAP | VERIFIED |
| `SlippageSample` (real fills) | SLIPPAGE | OBSERVED |
| `SlippageAssumption` | SLIPPAGE | ESTIMATED |
| `ConversionRate` | CONVERSION | VERIFIED, OBSERVED |

**Statuses:**
- `VERIFIED`, `OBSERVED`, `ESTIMATED` and `UNKNOWN` are declared.
- `EXPIRED` and `INVALID` are only derived, by `assess`.
- The source type limits the declared status:
  - broker documents, platform specifications and statements: VERIFIED or UNKNOWN;
  - fills, quotes and bars: OBSERVED;
  - estimates: ESTIMATED.

  So an estimate can never be declared verified, and a quote can never be declared a broker guarantee.

**Conflicts:** among usable records, only the highest status rank counts (VERIFIED > OBSERVED > ESTIMATED). Two disagreeing records of that rank are a **conflict**: both are reported and neither is used. Spread or fill samples of the same kind are combined instead.

**Never stored:** credentials, keys and account numbers. Free text is screened, and records have no such fields.

## 3. Units and conventions

- **Prices:** quote-currency price units. Points = price / point. Pips = price / (10 × point), defined only for 5- and 3-digit quotes, otherwise undefined (never guessed).
- **Monetary amounts:** `Decimal` (built from `str`, `int` or `Decimal`; floats are refused), carried at full precision.
- **Display rounding:** `round_money` rounds upwards (`ROUND_CEILING`) to the currency's minor units. That is an ISO table for common currencies; other units such as USC must be stated.
- **Times:** timezone-aware. Times are never converted between zones. A non-UTC or unverified basis is carried and reported.
- **Signs:** a cost is positive. Swap rates follow MT5: positive is a credit, negative a charge. Slippage is positive when adverse.

## 4. Spread methodology

- **Spread** = ask − bid from captured quotes. Bid ≥ ask, or a missing bid or ask, is invalid at construction.
- **MT5 bar `SPREAD`:** it is the bar's *minimum* spread in points. It is accepted only as `HISTORICAL_BARS` evidence of kind `MT5_BAR_SPREAD_POINTS`, converted with a verified point size, graded LOW and warned about. It is never a verified cost.
- **Distributions:** n, min, p50, p75, p90, p95, max and mean. Percentiles are nearest-rank (deterministic).
- **Groups:**
  - per recorded hour, labelled with the timestamp basis and never converted;
  - per supplied session label;
  - widening: the percentile inside named windows (e.g. around closures) versus outside, as a ratio.
- **Estimate:** the configured percentile of the combined samples. It needs `min_spread_samples`, otherwise the spread is unknown. Historical samples and current quotes are distinguished (`scope`). Current quotes are flagged, and the max age stops them describing old trades.
- **Leg cost** = spread / 2 × contract size × lots (relative to the mid price, in the profit currency). The entry leg uses evidence valid at the entry; each exit leg uses evidence valid at its own time.

## 5. Commission methodology

The convention and unit are always explicit. Each leg (the entry and every exit fill) is charged once:

| Convention | One leg of `lots` |
|---|---|
| `PER_LOT_PER_SIDE` | value × lots |
| `PER_LOT_ROUND_TRIP` | value / 2 × lots (exactly one round trip in total, including partial closes) |
| `PER_MILLION_NOTIONAL_PER_SIDE` / `_ROUND_TRIP` | value (or value / 2) × notional / 1,000,000 |
| `PER_TRANSACTION` | value per fill |
| `PERCENT_OF_NOTIONAL_PER_SIDE` | value / 100 × notional |

- **Notional:** `BASE_UNITS` (lots × contract size) or `PROFIT_CURRENCY` (× fill price).
- **Per-lot values:** they apply only when `lot_units` equals the verified contract size; otherwise the record is INVALID.
- **Zero:** a zero commission needs VERIFIED evidence with an effective period. "Commission-free" is never assumed.
- **Unknown:** an unknown commission is unknown, not zero.

## 6. Swap methodology

- **Charge units:** counted by `cost_evidence.rollover_charges` over `[entry, exit]` of each exit leg. It uses 17:00 New York, Monday–Friday, with the alternative 22:00 London reading; the larger count is used, and holidays are not modelled. The **triple weekday comes from the evidence**, with no Wednesday default.
- **Amount per rollover per lot:**
  - `POINTS`: rate × point × contract size, in the profit currency;
  - `CURRENCY_PER_LOT`: rate, in the stated currency;
  - `DISABLED`: 0, which needs VERIFIED evidence.
- **Leg swap** = amount × lots × units. Cost = −(signed swap).
- **Credits:** reported, and not counted in the trade's favour unless `count_swap_credits` is set. This matches the production risk engine.
- **Booked charges:** an actual charge (`SwapCharge`, matched by `trade_ref`) takes precedence over rates.
- **No rollover:** a holding period with no rollover has swap 0 by the schedule, stated as such; no evidence is needed.
- **Unknown:** missing rates, an unknown triple day with rollovers present, or a holding beyond 60 days (the schedule's bound) make the swap unknown.

## 7. Slippage methodology

- **Source:** only `EXECUTION_FILLS` (requested versus filled price). Candles and quotes are refused as sources, so OHLC data can never produce slippage.
- **Sign:** BUY = fill − requested; SELL = requested − fill. Positive is adverse, for long and short positions and for both legs.
- **Statistics:** mean, median, high-percentile adverse, adverse/favourable/zero counts, extremes, per session.
- **Estimate per side:** max(0, configured percentile) of the leg's fills (entry fills for entries, exit fills for exits). It needs `min_slippage_samples`, otherwise it is unknown.
- **Assumptions:** a `SlippageAssumption` is always ESTIMATED.

## 8. Currency conversion

- **Pairs:** a direct pair `src/dst` multiplies; an inverse pair `dst/src` divides. The same currency needs no evidence. Crosses through a third currency are **not** inferred, so they are unavailable.
- **Rate side:**
  - `conservative` makes a cost larger and a credit smaller: direct pair at the ask, inverse at the bid, and the reverse for credits;
  - `mid` is explicit and labelled.
- **Timing:** only rates usable at the **cost's own time** are used (the CONVERSION max age, measured in both directions), and the nearest one wins. Equally near rates that disagree are a conflict. So a current rate is never used for a historical cost.
- **Per part:** every converted part records its rate, side, direction and evidence ID. Exit legs and swap legs are converted at their own exit times.
- **Pips and R:** the account-currency total is converted back to the profit currency conservatively, which deliberately overstates rather than understates.

## 9. Instrument specifications

**Required fields:** base, quote and profit currencies; contract size; digits; point; tick size; volume minimum, step and maximum; optionally tick value and its currency.

**Checks:**
- base + quote = price family;
- point = 10^−digits;
- tick size is a multiple of the point;
- positive sizes;
- maximum ≥ minimum;
- tick value consistent with tick size × contract size in the profit currency.

The specification must be VERIFIED evidence for that exact symbol; `EURUSD` never serves `EURUSDc`. Trade volumes must fit the specification. Without a usable specification, nothing that depends on it is calculated.

## 10. Worked example (synthetic; `tests/cost_fixtures.py`)

**Set-up:** `EURUSDz` from "SyntheticTestBroker":
- contract size 100,000, 5 digits, profit currency USD, account currency USD;
- 1 lot long, entry Tue 2026-03-03 10:00Z, exit Thu 2026-03-05 10:00Z;
- stop distance 0.0020.

| Component | Evidence (synthetic) | Calculation | USD |
|---|---|---|---|
| Entry spread | 40 quotes: 20 × 0.00010, 20 × 0.00020; p95 = 0.00020 | 0.00020 / 2 × 100,000 × 1 | 10.00 |
| Exit spread | same | same | 10.00 |
| Entry commission | 7 USD per lot round trip | 7 / 2 × 1 | 3.50 |
| Exit commission | same | 7 / 2 × 1 | 3.50 |
| Swap | long −5 points, triple Wednesday | rollovers Tue (1) + Wed (3) = 4; −5 × 0.00001 × 100,000 = −5 per rollover; cost 4 × 5 | 20.00 |
| Entry slippage | 30 BUY fills: 10 × +0.00003, 10 × 0, 10 × −0.00001; p95 = 0.00003 | 0.00003 × 100,000 | 3.00 |
| Exit slippage | 30 SELL fills at +0.00002 adverse | 0.00002 × 100,000 | 2.00 |
| **Total** | completeness `COMPLETE`, confidence `OBSERVED` | | **52.00** |

That is 0.00052 in price, **5.2 pips** and **0.26 R**.

- **Same trade, EUR account:** with a EUR/USD quote of 1.0800/1.0802, each USD part is divided by the bid: 52 / 1.08 = 48.15 EUR.
- **Short version:** the swap is a credit (+1 point). It is reported and counted as 0 unless credits are enabled, in which case it is −4 USD.

## 11. Confidence and evidence status

Quality is explained with grades (`HIGH`, `MEDIUM`, `LOW`, `NONE`) and reasons. It never uses an invented percentage.

| Grade | When |
|---|---|
| HIGH | VERIFIED, verified timestamps, account type matching or not required |
| MEDIUM | OBSERVED, or timestamps unverified, or account type unstated |
| LOW | ESTIMATED, or MT5 bar spread values |
| NONE | not usable |

- **Reasons always include:** the source authority, the age at evaluation, and the sample size where applicable.
- **Sample sufficiency:** enforced by the estimates (minimum counts).
- **Estimate confidence:** a `CostEstimate`'s confidence is the weakest status among its components, or `NONE (incomplete)`.

## 12. Fail-closed rules (all tested)

1. **Missing is not zero:** an unknown or missing cost is `None`. The total is `None` unless every component is available; `known_subtotal` is always labelled partial.
2. **Unusable evidence is excluded:**
   - UNKNOWN records are never usable;
   - evidence outside its effective period, older than the max age, or with no validity bound at all is EXPIRED and not used;
   - invalid evidence (another account type or account currency, a lot-size mismatch) is not used;
   - conflicting evidence is reported and not used.
3. **Missing inputs block results:**
   - a missing rate blocks the component's account-currency amount, while the native amount is still shown;
   - a missing instrument specification blocks every component that depends on it.
4. **Labels are honest:**
   - `COMPLETE_WITH_ESTIMATES` and `includes_estimates` label estimates;
   - estimates cannot be declared verified;
   - reports never call estimated evidence complete;
   - the research view never subtracts zero for an unknown cost: net figures exist only when every trade's costs are net-evaluable.

## 13. Storage and provenance

`CostEvidenceRepository(root)` refuses any path inside production `data/`.

- **Raw evidence:** `evidence/<CATEGORY>/<id>.json`. Each file carries its format and version, the record and an integrity hash. Writes are atomic and exclusive (temporary file, fsync, hard link), and writing the same record twice is idempotent.
- **Derived results:** `derived/<id>.json`, naming the evidence IDs they were computed from.
- **Every load re-validates:** format, integrity, the record's own validation and the content address. One corrupt file fails the listing.
- **Not a database:** no tables, no migration, no journal. The hashes are unkeyed, so they detect damage, not forgery.

## 14. Research integration (opt-in, inert)

`research.request_for_replay_trade(trade, broker_symbol=…, account_currency=…, volume=…, account_type=…)` builds a request from a **completed** replay trade. Volume, account currency and account type must be given; nothing is assumed.

`research.cost_aware_view(replay_result, estimates)` returns:
- the gross metrics, copied unchanged;
- per-trade completeness;
- the known, estimated and unknown components;
- net R only when every completed trade has a net-evaluable estimate in R. Otherwise it gives `NET_UNAVAILABLE_COSTS_INCOMPLETE` with reasons, and without estimates `COSTS_NOT_SUPPLIED`.

**Inertness, verified by tests:**
- the replay result is never modified, and replay output is unchanged;
- nothing outside the package imports it;
- the replay implementation fingerprint does not cover it, so registrations are unaffected.

## 15. Collecting future evidence safely (not authorised now)

The order below is a proposal for your approval.

1. **Instrument specifications:** from the platform's symbol specification for each exact symbol (`BROKER_PLATFORM_SPEC`, VERIFIED, with an effective period).
2. **Commission and swap terms:**
   - from the broker's published terms (`BROKER_DOCUMENT`), with the exact account type and account currency; or
   - from account statements (`SwapCharge`).
3. **Spreads:** captured bid/ask quotes with verified UTC timestamps (`MARKET_QUOTES`), across sessions, including around closures.
4. **Slippage:** requested-versus-filled prices from real manual executions (`EXECUTION_FILLS`), with no fabrication.
5. **Conversion rates:** time-stamped quotes near each cost time.

Each record is stored through the repository and assessed at the evaluation time. Nothing is copied into production `COST_TERMS` without a separate decision.

## 16. Known limitations

- Holiday rescheduling of rollovers is not modelled, and only the New York 17:00 convention (with the London alternative) is supported.
- No cross-currency conversion through a third currency.
- Spread leg cost uses the half-spread-versus-mid convention.
- Estimates are percentile-based, with no statistical confidence intervals. Minimum sample sizes are research choices, not significance tests.
- Hashes are unkeyed, and the file store is local.
- Not validated against real broker fills, statements or published terms: none have been supplied.
- `CostEstimate.total_pips` and `total_r` assume the whole volume. Partial-exit price equivalents are averaged over the entry volume.

## 17. What remains unauthorised

- Populating real evidence.
- Connecting to MT5 or a broker, or retrieving account data.
- Changing production `COST_TERMS` or the cost-policy registry.
- Wiring the module into risk, trading, the application or replay.
- Running replays or registering experiments.
- Restarting services.
- Git.
