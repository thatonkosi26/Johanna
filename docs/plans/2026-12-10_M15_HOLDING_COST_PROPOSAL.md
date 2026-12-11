# M15 holding cost (swap): research and implementation proposal

Date: 2026-12-10 · Status: **option A accepted by the owner (2026-12-10)**: no M15 holding
period is invented, no maximum holding-period rule is introduced, swap-paying M15 directions
stay unverified and the journal is not migrated. Nothing here is approved, migrated or activated.

## 1. The question

M15 is Johanna's only decision-eligible timeframe. A manual M15 proposal can only be approved
when every cost is established. Swap is read live from MT5 on every evaluation and is never
configured. For a direction that **pays** swap, the cost depends on how many rollovers the
position crosses, and that depends on how long it is held. Today no M15 holding period exists,
so every swap-paying M15 direction is reported `COST_SWAP_HOLDING_NOT_APPROVED`, stays
**unverified** and receives no trade size.

The programme asked whether a bound can be derived **without an arbitrary restriction**.

## 2. What was inspected

| Area | Finding |
|---|---|
| Live swap (`risk_engine.py`, swap assessment) | A swap **credit or zero** is already `established` with cost 0: a credit is never counted in the trade's favour. Only a **negative** per-rollover amount needs a holding period. |
| Rollover schedule (`cost_evidence.py`) | 17:00 New York, Monday–Friday, with the 22:00 London alternative; the larger count is used. The triple day comes from the live symbol. Bank-holiday changes are not modelled (reported). |
| Holding window (`holding_window`, H-2) | Rollovers are counted from evaluation to entry expiry (next candle close) **plus** the approved holding hours. |
| Holding assumptions | `HoldingAssumption` accepts M15 (`TIMEFRAMES` includes it since Phase 7). `HOLDING_PROPOSALS` hold draft H1/H4/D1 values only (24 h, 5 d, 20 d); none is approved. **No M15 value is proposed.** |
| Production registry (journal v5 `cost_policy_record`) | `timeframe CHECK IN ('H1','H4','D1')`: an M15 holding record **cannot be stored** in the production journal today. Records are append-only by trigger. |
| Replay (`research/replay`) | Holding is measured as `holding_hours` when trades complete; a swap estimate needs `max_holding_candles` and otherwise reports `holding_unknown`. |
| History available | Only `EURUSDc_H1` has been converted. There is **no M15 history**, so no M15 holding-time distribution can be measured. The M15 analysis parameters are themselves marked provisional and unvalidated. |

## 3. Can a bound be derived without an arbitrary restriction?

**No, not today.** The reasons:

1. **The trade itself does not bound time.** A position closes at its stop or its target. There
   is no time stop, and price can stay between the two indefinitely. Entry, stop and target
   bound the *price* outcome, not the *duration*.
2. **No evidence bounds it empirically.** A defensible statistical bound (for example, the 95th
   percentile of M15 holding time for each strategy, from replay) needs M15 history. None is
   held. The H1 baseline is a different timeframe with different targets and is not a valid
   proxy.
3. **Every finite figure available would be a choice.** A fixed number of hours, a number of
   rollovers or a time stop are all restrictions someone has to choose. A time stop is also a
   trading rule (it closes positions) and needs execution, which is disabled.

One quantity **can** be derived without any choice: the **break-even rollover count**. That is
how many rollovers the trade can absorb before its net reward-to-risk falls below the minimum.
It is information, not a bound. It does not make the cost established.

## 4. Options for the owner

| Option | What it means | Production impact | Swap-paying M15 directions |
|---|---|---|---|
| **A. Keep as is** *(recommended now)* | No M15 holding value. | None. No migration. | Stay unverified: no trade size. |
| **B. Approve an M15 holding assumption** | You choose a number of hours used *only to estimate swap* (not a time stop). It is approved like any cost: typed back, 30-day expiry. | Needs a journal change (§5) applied with a verified backup. | Costed for the approved hours. A trade held longer pays more swap than estimated; flagging that would need position monitoring, which is not running. |
| **C. Time stop** | Close positions after N hours, so the assumption is true by construction. | Needs order execution, which is disabled, and a new trading rule. | **Not available** in this version. |
| **D. Show the break-even count** | Report, for each swap-paying proposal, the rollovers it can absorb. | None (display only). | Still unverified. Helps you choose B later. |

**Recommendation:** A now, optionally with D. Revisit B when M15 replay history exists, so that
the hours you approve can be justified by measured holding times rather than chosen.

## 5. Data model and migration (option B only, not applied)

Rebuilding `cost_policy_record` to widen its `CHECK` would copy append-only records and rebind
triggers and foreign keys. That is rejected: it risks the existing records.

Proposed instead: a separate migration that **adds** structures and alters nothing.

- New table `cost_policy_holding_record`: the same columns and fingerprint rule as the holding
  rows of `cost_policy_record`, with `timeframe CHECK IN ('M15','H1','H4','D1')`. Append-only
  triggers.
- Decisions on it reuse the existing decision table if its foreign key allows it. Otherwise
  they go in a matching `cost_policy_holding_decision` table with the same triggers (including
  the refusal of decisions on rejected or invalidated records).
- `CostPolicyRegistry.approved_records()` reads both tables. The gate's existing rule still
  applies: more than one approved holding for a timeframe means none is used.
- Ordering: v7 (decision-cycle tables) is staged and unregistered. The holding table would
  either join v7 before it is registered or become v8. Either way it is applied only when the
  backend starts, after the verified pre-migration backup, and only after you authorise it.

Before any production use: implement it on temporary journals; test idempotency, triggers,
backup and restore, and that a v6 journal reports `not_installed` and writes nothing; and get an
independent review.

## 6. What stays true whatever is chosen

- No holding period is introduced or approved on your behalf. None is pre-filled.
- Swap-paying M15 directions stay **unverified** until an M15 holding value is approved.
- Swap credits are never counted in a trade's favour.
- A holding assumption never closes, modifies or monitors a position.
- The Owner Decisions page (Admin › Owner Decisions) shows option A as the current decision.
