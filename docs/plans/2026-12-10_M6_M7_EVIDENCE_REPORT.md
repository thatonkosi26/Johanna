# M-6 / M-7 consolidated evidence report (2026-12-10)

**Purpose:** reuse what Johanna already holds for the account type (M-6, also called D14 in the
manual-trading register) and transaction costs (M-7, D15/D16). The owner asked not to repeat
any evidence collection. This report records the status each piece actually has. It does not
promote anything.

**Nothing in production was changed:**
- `COST_TERMS` and the cost-policy registry are unchanged, with no record and no approval.
- The manual-order policy is unchanged.
- No MT5 or Exness connection was made, and no holding-period rule was introduced.

**Naming caution:** the repository uses "D14" for two different things. The ledger's D14 is
the reference-data source hash `83f60789…4489`. M-6 in the manual-trading register is the
account-type confirmation. This report concerns M-6 only.

## 1. Existing evidence reused

| Source | What it holds | Kind |
|---|---|---|
| `artifacts/mt5-cost-evidence/mt5-cost-evidence-20261205T111520Z.json` (and `.csv`) | 5 Dec 2026, 11:15 UTC, read-only capture. Account currency USC (1 USD = 100 USC), leverage 1:2000, trade mode `real`. Symbol specifications (contract size 1,000; points; tick values; volume limits). Swap rates. Margin results. Broker-terms fingerprints. | **Snapshot.** Its quotes are stale Friday-close ticks (STALE), so its spreads are not trading costs. |
| `artifacts/mt5-cost-evidence/session-1/mt5-cost-evidence-20261207T004733Z.json` (and `.csv`) | 7 Dec 2026, 00:47–04:47 UTC: a bounded 4-hour capture, 17 timestamped quotes per instrument, all `OBSERVED`. The same specifications and swap rates as 5 Dec. | **Session evidence:** one market-hours session, early Asian hours. The file itself says `typical_cost_claim: false`. Every quote is listed in §2. |
| Owner's statements (2026-12-10) | Spreads 0.6 / 0.8 / 1.1 pips; account type; commission position | **Owner-reported observations;** their time is not recorded in the repository |
| `docs/D15_D16_MT5_COST_EVIDENCE_COLLECTOR.md` | Account-type method; 5 Dec capture; swap analysis; the D16 production pathway; blockers | Documentation of the above |
| `tests/test_d15_exness_cent_swap.py` (22 tests) | The transcribed Exness Standard Cent swap specifications and the hand-verified USC calculations. Covers the USDJPYc short at bid 161.272 (−9.177043 USC), 0.01-lot scaling, the Wednesday triple and the daylight-saving transitions. | Synthetic fixture built from the real specifications |
| `docs/CLAUDE_HANDOVER_2026-12-07.md` §4; ledger L9 | Session-1 summary; the 1.5-pip slippage assumption and its status | Project record |

No other spread series or broker screenshot for costs exists in the repository. The PNG files
under `docs/evidence/` are interface screenshots, not cost evidence.

## 2. Evidence by item

### M-6: account type (Exness Standard Cent, USC)

- **Read from the account:** all three MT5 indicators are true in both captures:
  - account currency USC;
  - the cent unit, reconciled from tick values;
  - the c-suffix symbols.

  Each capture records `INDICATED_NOT_CONCLUSIVE`, because MT5 has no account-type field.
- **From the owner:** the owner states that the account is Exness Standard Cent (2026-12-10)
  and has asked that this not be requested again.
- **Status:** **owner-stated and consistent with every MT5 indicator.** No Exness-issued
  document (Personal Area or official confirmation) is stored in the repository.
- **What M-6 needs to close:** the owner's own tick of "I confirm the account type" on
  Configuration › Manual Order Risk Policy, plus the expected account profile. "Copy into the
  fields" fills the profile from the connected account. Johanna does not record this on the
  owner's behalf: that confirmation is the owner's decision. No new evidence is needed for it.

### Commission (Standard Cent)

- **Reported position:** the project records Standard Cent as **understood to charge no
  commission** (`2026-12-09_AUTONOMOUS_LIVE_TRADING_BASELINE_PLAN.md`).
- **Official dated evidence:** **none held.** Both captures record `UNVERIFIED`, value `null`,
  and source `NOT_RETRIEVED`, because the Exness Help Centre refuses automated requests and
  MT5 publishes no commission rate. No Standard-account terms were borrowed. No official
  quotation or date has been invented here.
- **Why it matters:** `costs.models` accepts a **zero** commission only with VERIFIED evidence
  and an effective period ("commission-free" is never assumed). So the reported no-commission
  position cannot be admitted as a production cost record by itself.
- **Status:** **reported, not substantiated.** For research it may be used as a clearly
  labelled scenario ("commission assumed 0, unverified"), never as a verified cost.

### Slippage

- **Value:** 1.5 pips adverse per execution (3.0 pips round trip).
- **Origin:** a provisional research assumption approved by the owner (handover 2026-12-07 §4;
  ledger L9).
- **Status:** **provisional research assumption.** It is not an observed fill statistic and not
  a production cost record. The temporary Costs & Evidence workbench can hold it as a labelled
  provisional record; the workbench tests use exactly this text. No such record is stored
  anywhere. It has not been promoted.

### Spreads

The spread figures come from **three different kinds of observation**. They are kept apart
and none overrides another. Spread varies by time of day and session, so different
observations can legitimately differ.

**(a) Individual quote: 5 Dec capture (one stale tick per instrument).** Captured
2026-12-05 11:15:20 UTC; the market was closed, so each quote is the last Friday tick.

| Instrument | Tick time (UTC) | Quote age at capture | Bid / ask | Spread | Status |
|---|---|---|---|---|---|
| EURUSDc | 2026-12-04 21:58:56 | 13.3 h | 1.08273 / 1.08279 | 6 points (0.6 pip) | STALE |
| GBPUSDc | 2026-12-04 21:58:58 | 13.3 h | 1.29875 / 1.29906 | 31 points (3.1 pips) | STALE |
| USDJPYc | 2026-12-04 21:58:57 | 13.3 h | 160.706 / 160.724 | 18 points (1.8 pips) | STALE |

Single Friday-close ticks: neither session evidence nor a typical cost.

**(b) Session evidence: 7 Dec "session-1" (bounded capture, 17 passes, 900-second interval).**
Each pass reads the three instruments one after another, so each quote carries its own tick
time. All 51 quotes are `OBSERVED`. The capture records `typical_cost_claim: false`. It covers
2026-12-07 00:47–04:47 UTC, Monday morning in Asian hours (02:47–06:47 SAST).

| Pass | Captured (UTC) | EURUSDc: tick time · bid / ask · spread | GBPUSDc: tick time · bid / ask · spread | USDJPYc: tick time · bid / ask · spread |
|---|---|---|---|---|
| 1 | 00:47:33 | 00:47:33 · 1.08263 / 1.08269 · 6 pt (0.6 pip) | 00:47:33 · 1.29864 / 1.29872 · 8 pt (0.8 pip) | 00:47:33 · 160.654 / 160.664 · 10 pt (1 pip) |
| 2 | 01:02:33 | 01:02:32 · 1.08287 / 1.08293 · 6 pt (0.6 pip) | 01:02:32 · 1.29891 / 1.29899 · 8 pt (0.8 pip) | 01:02:33 · 160.782 / 160.792 · 10 pt (1 pip) |
| 3 | 01:17:33 | 01:17:30 · 1.08314 / 1.08320 · 6 pt (0.6 pip) | 01:17:27 · 1.29897 / 1.29905 · 8 pt (0.8 pip) | 01:17:33 · 160.745 / 160.755 · 10 pt (1 pip) |
| 4 | 01:32:33 | 01:32:33 · 1.08226 / 1.08232 · 6 pt (0.6 pip) | 01:32:32 · 1.29815 / 1.29823 · 8 pt (0.8 pip) | 01:32:32 · 160.863 / 160.873 · 10 pt (1 pip) |
| 5 | 01:47:33 | 01:47:32 · 1.08240 / 1.08246 · 6 pt (0.6 pip) | 01:47:32 · 1.29822 / 1.29830 · 8 pt (0.8 pip) | 01:47:32 · 160.865 / 160.875 · 10 pt (1 pip) |
| 6 | 02:02:33 | 02:02:30 · 1.08216 / 1.08222 · 6 pt (0.6 pip) | 02:02:32 · 1.29817 / 1.29825 · 8 pt (0.8 pip) | 02:02:31 · 160.840 / 160.850 · 10 pt (1 pip) |
| 7 | 02:17:33 | 02:17:32 · 1.08182 / 1.08188 · 6 pt (0.6 pip) | 02:17:30 · 1.29803 / 1.29811 · 8 pt (0.8 pip) | 02:17:33 · 160.863 / 160.873 · 10 pt (1 pip) |
| 8 | 02:32:33 | 02:32:30 · 1.08173 / 1.08179 · 6 pt (0.6 pip) | 02:32:33 · 1.29781 / 1.29789 · 8 pt (0.8 pip) | 02:32:32 · 160.883 / 160.893 · 10 pt (1 pip) |
| 9 | 02:47:33 | 02:47:33 · 1.08179 / 1.08185 · 6 pt (0.6 pip) | 02:47:33 · 1.29768 / 1.29776 · 8 pt (0.8 pip) | 02:47:33 · 160.914 / 160.924 · 10 pt (1 pip) |
| 10 | 03:02:33 | 03:02:32 · 1.08174 / 1.08180 · 6 pt (0.6 pip) | 03:02:32 · 1.29775 / 1.29783 · 8 pt (0.8 pip) | 03:02:31 · 160.968 / 160.978 · 10 pt (1 pip) |
| 11 | 03:17:33 | 03:17:28 · 1.08191 / 1.08197 · 6 pt (0.6 pip) | 03:17:26 · 1.29826 / 1.29834 · 8 pt (0.8 pip) | 03:17:32 · 160.943 / 160.953 · 10 pt (1 pip) |
| 12 | 03:32:33 | 03:32:22 · 1.08226 / 1.08232 · 6 pt (0.6 pip) | 03:32:31 · 1.29866 / 1.29874 · 8 pt (0.8 pip) | 03:32:32 · 160.927 / 160.937 · 10 pt (1 pip) |
| 13 | 03:47:33 | 03:47:30 · 1.08207 / 1.08213 · 6 pt (0.6 pip) | 03:47:30 · 1.29841 / 1.29849 · 8 pt (0.8 pip) | 03:47:32 · 160.940 / 160.950 · 10 pt (1 pip) |
| 14 | 04:02:33 | 04:02:20 · 1.08230 / 1.08236 · 6 pt (0.6 pip) | 04:02:31 · 1.29877 / 1.29885 · 8 pt (0.8 pip) | 04:02:33 · 160.877 / 160.887 · 10 pt (1 pip) |
| 15 | 04:17:33 | 04:17:33 · 1.08228 / 1.08234 · 6 pt (0.6 pip) | 04:17:33 · 1.29870 / 1.29878 · 8 pt (0.8 pip) | 04:17:33 · 160.844 / 160.854 · 10 pt (1 pip) |
| 16 | 04:32:33 | 04:32:32 · 1.08212 / 1.08218 · 6 pt (0.6 pip) | 04:32:32 · 1.29837 / 1.29845 · 8 pt (0.8 pip) | 04:32:33 · 160.873 / 160.883 · 10 pt (1 pip) |
| 17 | 04:47:33 | 04:47:31 · 1.08200 / 1.08206 · 6 pt (0.6 pip) | 04:47:15 · 1.29834 / 1.29842 · 8 pt (0.8 pip) | 04:47:17 · 160.886 / 160.896 · 10 pt (1 pip) |

**Session summary:** EURUSDc 0.6 pip, GBPUSDc 0.8 pip and USDJPYc 1.0 pip. In this session
each spread was constant (minimum = median = maximum). It is one session in one time window,
not a representative series across sessions.

**(c) Owner-reported observations (separate, not stored in the repository).**

| Instrument | Reported spread | Time of observation | Status |
|---|---|---|---|
| EURUSDc | 0.6 pip | not recorded in the repository | Owner-reported; matches (b) |
| GBPUSDc | 0.8 pip | not recorded in the repository | Owner-reported; matches (b) |
| USDJPYc | 1.1 pips | not recorded in the repository | Owner-reported **separate observation**. It differs from the 1.0 pip in (b), which is expected for a different moment. Not a correction of (b), and (b) is not a correction of it. |

If the owner can say when the 1.1-pip USDJPYc reading was taken, or has a screenshot, it can be
added to (c) with its timestamp. Nothing needs to be collected again.

**Production treatment:** spread is never a cost record. It is read live from MT5 at every
evaluation (`SPREAD_LIVE_ONLY`) and counted once inside the price distances. **The spread needs
no approval and does not block anything.** All the observations above are research evidence
only.

### Swap and holding costs

- **Specifications:** identical in both captures. Points mode; triple swap on Wednesday.

  | Instrument | Long (points per lot per rollover) | Short (points per lot per rollover) |
  |---|---|---|
  | EURUSDc | −5.8 | 0.0 |
  | GBPUSDc | −1.6 | −1.0 |
  | USDJPYc | 0.0 | −14.7 |

- **Calculations:** independently verified and pinned by the 22 tests in
  `test_d15_exness_cent_swap.py`. Rollover handling: 17:00 New York, the larger count with the
  22:00 London reading, Wednesday ×3, none at weekends.
- **Production treatment:** the live MT5 rate is authoritative (`SWAP_LIVE_ONLY`). A credit is
  never counted in Johanna's favour.
- **Directions with zero swap need nothing more:** EURUSDc short and USDJPYc long.
- **Directions that pay swap need an approved holding period:** EURUSDc long, GBPUSDc long and
  short, and USDJPYc short. Without one, the number of rollovers cannot be bounded.
- **M15 holding period:** **not introduced.** The owner's instruction not to introduce a
  maximum-holding-period rule remains in force. The strategies define no time stop, and the
  baseline protocol has `max_holding_candles = None`. Consequence: **the swap-paying M15
  directions above stay UNVERIFIED on cost in production.** Only an owner decision can change
  that, either a holding bound or a different swap treatment, and a registry migration would
  also be needed.

## 3. Registry and workbench inventory

| Store | Holds | Reusable? |
|---|---|---|
| Production cost-policy registry (journal v6) | No records, no approvals (D16 status; unchanged) | Nothing to reuse |
| Costs & Evidence workbench | Temporary journals only. Production writes are disabled by design, and sessions are deleted when the backend stops. | Nothing persists. It suits research what-ifs, not production. |
| `artifacts/mt5-cost-evidence/*` | The two captures above | Yes, for instrument specifications, swap rates and research spread observations |

**Needs formal recording before production use** (through `costs/admission.py` → registry →
owner approval with the value typed back):
- commission;
- slippage;
- holding period.

**Needs no recording:**
- spread, swap rates and instrument specifications are read live from MT5;
- conversion is a fixed rule (USC = USD ÷ 100).

**Tooling gap:** there is still no operator tool to record and approve registry entries. The
only route is `CostPolicyRegistry.decide(actor="user", confirmed_value=…)` in Python. Building
one needs separate authorisation.

## 4. Summary

| Category | Items |
|---|---|
| **Existing evidence reused** | Both MT5 captures; specifications; swap rates; session-1 spreads; the 22 verified swap tests; the documented 1.5-pip assumption; the owner's statements |
| **Sufficiently substantiated** | Instrument specifications (contract 1,000, points, tick values, volume limits, margin in USC). Swap rates and the rollover method. USC account currency and the cent unit. Session-1 spreads as timestamped session evidence: EURUSDc 0.6, GBPUSDc 0.8, USDJPYc 1.0 pip (2026-12-07, 00:47–04:47 UTC). |
| **Owner-stated, consistent, not document-verified** | Account type Standard Cent (M-6); no-commission position; owner-reported spreads (USDJPYc 1.1 pips is a separate observation whose time is not recorded) |
| **Provisional research assumptions** | Slippage 1.5 pips per execution. Commission 0 as a labelled research scenario only. Session-1 spreads as a single-session proxy. |
| **Genuinely missing** | Official dated Standard Cent commission statement. An approved slippage bound or observed fills. An M15 holding treatment for swap-paying directions (not introduced, by instruction). An operator recording and approval tool. The owner's M-6 tick. |
| **Blocked in production, and why** | **Every proposal stays UNVERIFIED with no volume.** Commission and slippage have no approved registry record, the gate is fail-closed, and missing costs are never zero. Even with those approved, the swap-paying M15 directions would stay UNVERIFIED without a holding treatment. Manual orders also need M-6, plus the M-1, M-2, M-3 and M-5 values (suggested defaults are available; the owner saves them). |

## 5. Research use (allowed, labelled)

Research calculations (replay, workbench, what-if) may use these as scenario inputs:
- session-1 spreads;
- the specification and swap data;
- slippage of 1.5 pips per execution (provisional);
- commission 0 (unverified scenario).

Every result must carry those labels and is never a production cost or approval.
