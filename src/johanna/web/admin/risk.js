import { ANALYSIS_TIMEFRAMES, POLL, state } from "../shared/state.js";
import { emptyState, esc, pageHeading, prefs, reasonText, setInner, stamp, stampSeconds } from "../shared/format.js";
import { fetchJson, malformed } from "../shared/api.js";
import { hooks } from "../shared/hooks.js";
import { blockedMarkup, categorySummary, costIntelligenceMarkup, costReadinessMarkup, exposureMarkup, marginRows as marginRowsFor, reasonItem, refreshCostReadiness } from "./cost_risk.js";
import { RESEARCH_RISK_APPROVED, STRATEGIES, STRATEGY_IDS, STRATEGY_LABEL, coordinatorStateLabel, eligibilityBanner, ensureTimeframePolicy, notDecisionEligibleText, researchWording, timeframeEligibility } from "./strategies.js";

// ---------------------------------------------------------------- risk management (Phase 4)
// Proposed trade parameters from /api/risk/proposal for the selected pair, timeframe and
// strategy (the endpoint's existing ``strategy`` parameter; default trend continuation).
// Read-only: there are no order, buy or sell controls, and nothing here implies execution.
export const DEFAULT_RISK_STRATEGY = "trend_continuation";
export const riskStrategy = () => (STRATEGY_IDS.includes(state.risk.strategy) ? state.risk.strategy : DEFAULT_RISK_STRATEGY);
// Choosing another strategy requests that strategy's proposal; the previous answer is never
// shown under the new selection (its key differs).
export function setRiskStrategy(value) {
  if (!STRATEGY_IDS.includes(value) || value === riskStrategy()) return;
  state.risk.strategy = value;
  renderRisk();
  if (riskActive()) hooks.livePolling?.risk?.now();
}
export function riskStrategySelect() {
  const current = riskStrategy();
  return `<label class="sr-only" for="risk-strategy-select">Strategy</label><select class="select" id="risk-strategy-select" title="Which strategy's candidate the risk proposal is for">${STRATEGIES.map(([id, name]) => `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(name)}</option>`).join("")}</select>`;
}
export const RISK_PAIRS = ["EURUSD", "GBPUSD", "USDJPY"]; // the backend's supported instruments
export const RISK_EXPIRE_MS = 65000;
export const RISK_STATUS = {
  APPROVED_FOR_MANUAL_REVIEW: ["Approved for manual review", "verified"],
  REJECTED: ["Rejected", "invalid"],
  UNVERIFIED: ["Unverified", "unverified"],
};
export const RISK_AREAS = [["data", "Data & setup"], ["construction", "Entry, SL & TP"], ["per_trade_risk", "Per-trade risk"], ["daily_risk", "Daily risk"], ["broker", "Broker"], ["margin", "Margin"], ["costs", "Costs (net 1:2)"], ["exposure", "Exposure & correlation"]];

export const riskKey = () => `${prefs().selected_currency_pair}|${prefs().selected_chart_timeframe}|${riskStrategy()}`;
export function riskProblem() {
  if (!RISK_PAIRS.includes(prefs().selected_currency_pair)) return `Proposals are available for ${RISK_PAIRS.join(", ")}; the selected pair is ${prefs().selected_currency_pair || "none"}.`;
  if (!ANALYSIS_TIMEFRAMES.includes(prefs().selected_chart_timeframe)) return `Proposals use the T6 analysis timeframes ${ANALYSIS_TIMEFRAMES.join(", ")}; the selected timeframe is ${prefs().selected_chart_timeframe}.`;
  return null;
}
export const riskActive = () => state.page === "risk" && !riskProblem() && !state.error;
export const riskExpired = () => !state.risk.receivedAt || Date.now() - state.risk.receivedAt > RISK_EXPIRE_MS;
export const riskInterval = () => POLL.riskMs;
export const num = (value, digits = 2) => (typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—");
// Net reward:risk is "estimated" (every cost incl. a slippage bound established) or "unverified".
export function netText(net) {
  if (!net) return "—";
  if (net.status === "estimated" && net.value != null) return `1 : ${num(net.value)} · estimated (commission, swap, slippage bound)`;
  return "Unverified · costs not established";
}
// A volume is shown as proposed only when sizing is verified (costs included).
export function volumeText(sizing) {
  if (sizing.volume != null) return `${plainNum(sizing.volume)} lots (includes transaction costs)`;
  const ill = sizing.illustrative_volume_price_risk_only;
  if (ill && ill.value != null) return `No actionable volume · ${plainNum(ill.value)} lots illustrative (UNVERIFIED, price risk only)`;
  return "—";
}
export const plainNum = (value) => (typeof value === "number" && Number.isFinite(value) ? String(value) : "—");

// The RE status as shown. An approval on a research-only (or unconfirmed) timeframe is never
// presented as "approved for manual review" (DD-06): the status itself is unchanged.
export function riskStatusLabel(status, timeframe) {
  if (status === "APPROVED_FOR_MANUAL_REVIEW" && timeframe && researchWording(timeframe)) return [RESEARCH_RISK_APPROVED, "research"];
  return RISK_STATUS[status] ?? ["Unavailable", "unavailable"];
}
export function riskStatusChip(status, timeframe = null) {
  const [label, tone] = riskStatusLabel(status, timeframe);
  const research = tone === "research";
  return `<span class="field-chip validation ${tone}" id="risk-status-chip" data-risk-status="${esc(status ?? "none")}"${research ? " data-research-wording" : ""}>${esc(label)}</span>${research ? ` <span class="field-chip research-not-eligible" data-not-decision-eligible>${esc(notDecisionEligibleText(timeframe))}</span>` : ""}`;
}
const riskTimeframe = () => (state.risk.key === riskKey() ? state.risk.payload?.timeframe : null) ?? prefs().selected_chart_timeframe;
export function riskRows(rows) {
  return `<div class="info-list">${rows.map(([label, value, key]) => `<div class="info-row"${key ? ` data-risk-field="${esc(key)}"` : ""}><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div>`;
}

export function riskContent() {
  const problem = riskProblem();
  if (problem) return `<section class="panel">${emptyState("No proposal for this selection", problem)}</section>`;
  const { payload, error, key } = state.risk;
  const data = key === riskKey() ? payload : null;
  if (!data) {
    if (error) return `<section class="panel">${emptyState("Proposal unavailable", error.message || reasonText(error.reason), "error-state")}</section>`;
    return `<section class="panel">${emptyState("Evaluating", "Waiting for the first risk evaluation from the backend.")}</section>`;
  }
  const stale = Boolean(error) || riskExpired();
  const setup = data.setup ?? {};
  const p = data.proposal;
  const sizing = data.sizing ?? {};
  const daily = data.daily_risk ?? {};
  const margin = data.margin ?? {};
  const cur = sizing.currency ?? "USC";
  const freshness = stale
    ? `<div class="risk-stale" id="risk-stale">Not current: evaluated ${esc(stampSeconds(data.evaluated_at_utc))}${error ? ` · ${esc(error.message || reasonText(error.reason))}` : ""}. Do not use these parameters.</div>`
    : "";
  const reasons = (list, cls) => list.length ? `<ul class="risk-list ${cls}">${list.map(reasonItem).join("")}</ul>` : "";
  const setupRows = [
    ["Setup", setup.setup ? `${setup.setup.replaceAll("_", " ")}${setup.direction ? ` · ${setup.direction}` : ""}` : "—", "setup"],
    ["T6 decision", setup.t6_outcome ? `${setup.t6_outcome} · rule ${setup.t6_rule}` : "—", "t6"],
    ["Snapshot", setup.snapshot_id ?? "—"],
    ["T6 evaluated", stampSeconds(setup.evaluated_at_utc)],
    ["Risk evaluated", stampSeconds(data.evaluated_at_utc)],
  ];
  const proposalRows = p ? [
    ["Direction (proposed)", data.direction ?? "—", "direction"],
    ["Entry (proposed)", `${plainNum(p.entry_price)} · ${p.entry_side} side`, "entry"],
    ["Entry condition", p.entry_condition, "entry_condition"],
    ["Stop-loss (proposed)", `${plainNum(p.stop_loss)} · ${p.stop_loss_basis}`, "stop_loss"],
    ["Take-profit (proposed)", `${plainNum(p.take_profit)} · ${p.take_profit_basis}`, "take_profit"],
    ["SL / TP distance", `${num(p.stop_loss_distance_points, 0)} / ${num(p.take_profit_distance_points, 0)} points`],
    ["Reward : risk (gross)", p.gross_reward_risk != null ? `1 : ${num(p.gross_reward_risk)} · spread included; excludes commission, swap, slippage` : "—", "gross_reward_risk"],
    ["Reward : risk (net)", netText(data.net_reward_risk), "net_reward_risk"],
    ["Volume (proposed)", volumeText(sizing), "volume"],
    ["Estimated loss at SL (incl. costs)", sizing.estimated_loss != null ? `${num(sizing.estimated_loss)} ${cur} · price ${num(sizing.estimated_price_loss)} + costs ${num(sizing.estimated_costs)}` : "Not established (costs unverified)", "estimated_loss"],
    ["Estimated reward at TP (gross / net)", sizing.estimated_reward_gross != null ? `${num(sizing.estimated_reward_gross)} / ${num(sizing.estimated_reward_net)} ${cur}` : "Not established (costs unverified)", "estimated_reward"],
  ] : [];
  const riskRowsList = [
    ["Reference capital", sizing.equity != null ? `equity ${num(sizing.equity)} ${cur}` : "—"],
    ["Max risk per trade", sizing.max_risk_per_trade != null ? `${num(sizing.max_risk_per_trade)} ${cur} (${num(data.policy.max_risk_per_trade * 100, 1)}%)` : `${num(data.policy.max_risk_per_trade * 100, 1)}% of equity`, "max_risk"],
    ["Sizing status", sizing.status ? `${sizing.status} · ${sizing.includes_costs ? "includes applicable transaction costs" : "transaction costs not established: no actionable volume"}` : "—", "sizing_status"],
    ["Risk budget", sizing.risk_budget != null ? `${num(sizing.risk_budget)} ${cur} (${sizing.risk_budget_basis})` : "—", "risk_budget"],
    ["Price loss per lot (tick / contract)", sizing.loss_per_lot ? `${num(sizing.loss_per_lot.tick_value_method)} / ${num(sizing.loss_per_lot.contract_size_method)} ${cur}` : "—"],
    ["Costs per lot (commission / swap / slippage)", sizing.loss_per_lot ? [sizing.loss_per_lot.commission, sizing.loss_per_lot.swap, sizing.loss_per_lot.slippage].map((value) => (value == null ? "unverified" : num(value, 4))).join(" / ") : "—", "costs_per_lot"],
    ["Total loss per lot (price + costs)", sizing.loss_per_lot?.total != null ? `${num(sizing.loss_per_lot.total, 4)} ${cur}` : "Not established", "total_per_lot"],
    ["Volume (theoretical → rounded down)", sizing.theoretical_volume != null ? `${num(sizing.theoretical_volume, 4)} → ${sizing.volume ?? "below minimum"}` : "—"],
    ["Broker volume", sizing.broker_volume ? `min ${sizing.broker_volume.min} · max ${sizing.broker_volume.max} · step ${sizing.broker_volume.step} · contract ${sizing.broker_volume.contract_size}` : "—"],
    ["MT5 calculator (loss / reward)", sizing.mt5_calculator ? `${num(sizing.mt5_calculator.loss_at_stop)} / ${num(sizing.mt5_calculator.reward_at_target)} ${cur}${sizing.mt5_calculator.volume != null ? ` at ${sizing.mt5_calculator.volume} lots (minimum-volume check)` : ""}` : "—", "mt5_calculator"],
  ];
  const dailyRows = [
    ["Status", daily.status ?? "—", "daily_status"],
    ["Reference capital", daily.reference_capital ? `${num(daily.reference_capital.value)} ${cur} · min(balance, equity) = ${daily.reference_capital.from}` : "Unverified", "daily_reference"],
    ["Trading day (broker server)", daily.trading_day ? `${stamp(daily.trading_day.start_utc)} → ${stamp(daily.trading_day.end_utc)}` : "—"],
    ["Daily limit", daily.limit != null ? `${num(daily.limit)} ${cur} (${num(data.policy.max_daily_risk * 100, 1)}%)` : "—", "daily_limit"],
    ["Realised losses today", daily.realised_losses != null ? `${num(daily.realised_losses)} ${cur}` : "Unverified"],
    ["Open position risk", daily.open_position_risk != null ? `${num(daily.open_position_risk)} ${cur} (${daily.positions} open)` : "Unverified"],
    ["Pending order risk", daily.pending_order_risk != null ? `${num(daily.pending_order_risk)} ${cur} (${daily.pending_orders} pending)` : "Unverified"],
    ["Remaining allowance", daily.remaining != null ? `${num(daily.remaining)} ${cur}` : "Unverified", "daily_remaining"],
    ["Utilisation (used / limit)", daily.used != null && daily.limit ? `${num(daily.used)} / ${num(daily.limit)} ${cur} (${num((daily.used / daily.limit) * 100, 1)} %)` : "Unverified", "daily_utilisation"],
    ["This proposal (incl. costs)", daily.proposed != null ? `${num(daily.proposed)} ${cur} · remaining after ${num(daily.remaining_after)}` : "Not established", "daily_proposed"],
  ];
  const marginRows = marginRowsFor(margin, cur);
  const validations = RISK_AREAS.map(([areaKey, label]) => {
    const v = data.validations?.[areaKey] ?? { status: "not_evaluated", checks: [] };
    return `<div class="info-row" data-validation="${areaKey}"><span>${esc(label)}</span><strong class="check-${v.status === "passed" ? "consistent" : v.status === "failed" ? "discrepancy" : "not_checkable"}">${esc(v.status.replaceAll("_", " "))}${v.checks.length ? `<small> · ${esc(v.checks.map((c) => c.detail).join("; "))}</small>` : ""}</strong></div>`;
  }).join("");
  const costs = data.costs ? riskRows([
    ["Spread", `${data.costs.spread.points ?? "—"} points · ${data.costs.spread.treatment}`],
    ["Commission", `${data.costs.commission.status} · ${data.costs.commission.treatment}${data.costs.commission.per_lot_round_trip != null ? ` (${data.costs.commission.per_lot_round_trip} ${cur}/lot round trip; ${data.costs.commission.source})` : ""}`, "cost_commission"],
    ["Swap", `${data.costs.swap.status} · ${data.costs.swap.summary} (mode ${data.costs.swap.mode ?? "—"}; long ${plainNum(data.costs.swap.long_rate)}, short ${plainNum(data.costs.swap.short_rate)}; triple on ${data.costs.swap.triple_swap_day ?? "—"})`, "cost_swap"],
    ["Slippage", `${data.costs.slippage.status} · ${data.costs.slippage.treatment}`, "cost_slippage"],
    ["Net assumptions", (data.net_reward_risk?.assumptions ?? []).join(" · ")],
  ]) : "";
  return `${freshness}${candidateVerdict(data)}
    ${eligibilityBanner(data.timeframe)}
    <div class="risk-banner" id="risk-banner">${esc(data.note)}</div>
    ${data.net_reward_risk?.status === "unverified" ? `<div class="risk-stale" id="risk-net-unverified">Net costs unverified: the 1:2 reward:risk requirement after costs is NOT established${data.costs?.slippage?.status === "unmodelled" ? " because slippage is unmodelled (no verified estimate or bound)" : ""}${data.costs?.commission?.status === "unverified" ? "; no verified commission rate" : ""}. The gross ratio alone does not qualify this proposal, and no volume is verified against the 0.5% limit.</div>` : ""}
    ${categorySummary(data)}
    ${data.rejection_reasons.length ? `<section class="panel"><div class="panel-head"><span class="panel-title">Rejection reasons</span><span class="panel-meta">${data.rejection_reasons.length}</span></div>${reasons(data.rejection_reasons, "rejections")}</section>` : ""}
    ${data.unverified.length ? `<section class="panel"><div class="panel-head"><span class="panel-title">Unverified</span><span class="panel-meta">BLOCKS APPROVAL</span></div>${reasons(data.unverified, "unverified-list")}</section>` : ""}
    ${blockedMarkup(data)}
    <div class="account-grid risk-main">
      <section class="panel"><div class="panel-head"><span class="panel-title">Proposed trade parameters</span><span class="panel-meta">NOT AN ORDER</span></div><div id="risk-proposal">${p ? riskRows(proposalRows) : emptyState("No proposed parameters", "No trade was constructed; see the reasons above.")}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Daily risk</span><span class="panel-meta">${esc(String(daily.status ?? "—").toUpperCase())}</span></div><div id="risk-daily">${riskRows(dailyRows)}</div></section>
    </div>
    <details class="disclosure" id="risk-details"${state.risk.detailsOpen ? " open" : ""}><summary>How Johanna worked this out</summary>
    ${strategyAuthorisationMarkup(data)}
    <div class="account-grid">
      <section class="panel"><div class="panel-head"><span class="panel-title">Technical setup</span><span class="panel-meta">${esc(data.symbol)}${data.broker_symbol ? ` · ${esc(data.broker_symbol)}` : ""} · ${esc(data.timeframe)}</span></div><div id="risk-setup">${riskRows(setupRows)}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Validations</span><span class="panel-meta">ALL MUST PASS</span></div><div class="info-list" id="risk-validations">${validations}</div></section>
    </div>
    <div class="account-grid">
      <section class="panel"><div class="panel-head"><span class="panel-title">Position sizing</span><span class="panel-meta">${esc(cur)}</span></div><div id="risk-sizing">${riskRows(riskRowsList)}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Margin</span><span class="panel-meta">READ-ONLY CALCULATION</span></div><div id="risk-margin">${riskRows(marginRows)}</div></section>
    </div>
    <div class="account-grid">${exposureMarkup(data)}${costIntelligenceMarkup(data)}</div>
    ${costs ? `<section class="panel"><div class="panel-head"><span class="panel-title">Costs &amp; assumptions</span></div><div id="risk-costs">${costs}</div></section>` : ""}
    ${costReadinessMarkup()}
    </details>
    ${data.warnings.length ? `<div class="panel-note account-note" id="risk-warnings">${data.warnings.map(esc).join(" · ")}</div>` : ""}`;
}

export function riskPage() {
  const status = state.risk.key === riskKey() ? state.risk.payload?.status : null;
  return `${pageHeading("Risk Proposals", "Would Johanna take a trade on the selected market right now, and how big would it be? A proposal is never an order.", `${riskStrategySelect()}<span id="risk-heading-badge">${riskStatusChip(status, riskTimeframe())}</span>`)}<div id="risk-content">${riskContent()}</div>`;
}

export function renderRisk() {
  if (state.page !== "risk") return;
  const status = state.risk.key === riskKey() ? state.risk.payload?.status : null;
  setInner(document.querySelector("#risk-heading-badge"), riskStatusChip(status, riskTimeframe()));
  setInner(document.querySelector("#risk-content"), riskContent());
}

export async function refreshRisk(poller) {
  const key = riskKey();
  const [symbol, timeframe, strategy] = key.split("|");
  const seq = ++state.risk.seq;
  const query = new URLSearchParams({ symbol, timeframe, strategy });
  ensureTimeframePolicy().then((changed) => { if (changed) renderRisk(); });
  refreshCostReadiness(poller).then(() => renderRisk()).catch(() => {});
  const result = await fetchJson(`/api/risk/proposal?${query}`, poller, POLL.riskTimeoutMs);
  if (result.aborted || seq !== state.risk.seq || key !== riskKey()) return "aborted";
  const payload = result.payload;
  const error = result.error ?? (typeof payload?.status === "string" && payload?.symbol === symbol && Array.isArray(payload?.rejection_reasons) ? null : malformed());
  if (error) {
    state.risk.error = error;
  } else {
    state.risk.payload = payload;
    state.risk.key = key;
    state.risk.receivedAt = Date.now();
    state.risk.error = null;
  }
  renderRisk();
  return !error;
}

// The coordinator decision Phase 4 enforced for this strategy (``strategy_authorisation``) and the
// market-ambiguity check (``market_ambiguity``), verbatim. Absent blocks are stated as absent:
// Phase 4 stopped before reaching that check (its reasons are listed above).
export function strategyAuthorisationMarkup(data) {
  const auth = data.strategy_authorisation;
  const ambiguity = data.market_ambiguity;
  const sid = data.setup?.setup && STRATEGY_IDS.includes(data.setup.setup) ? data.setup.setup : riskStrategy();
  const rows = [
    ["Strategy", STRATEGY_LABEL[sid] ?? sid, "strategy"],
    ["Strategy version", data.setup?.strategy_version ?? "—", "strategy_version"],
    ["Coordinator authorisation", auth ? `${auth.authorised ? "Authorised" : "Not authorised"} · ${auth.reason ?? "no reason given"}` : "Not reached: no coordinator check was recorded for this proposal", "authorisation"],
    ["Coordinator state", auth?.coordinator_state ? coordinatorStateLabel(auth.coordinator_state, researchWording(data.timeframe)).replaceAll("_", " ") : "—", "coordinator_state"],
    ["Coordinator preferred", auth ? (auth.preferred ? STRATEGY_LABEL[auth.preferred] ?? auth.preferred : "none") : "—", "coordinator_preferred"],
    ["Market ambiguity", ambiguity ? `directional bias ${String(ambiguity.directional_bias ?? "unknown").replaceAll("_", " ")}${ambiguity.trusted === false ? " · not trusted" : ""}` : "Not reached", "market_ambiguity"],
  ];
  return `<section class="panel" id="risk-strategy"><div class="panel-head"><span class="panel-title">Strategy &amp; coordinator</span><span class="panel-meta">${esc(STRATEGY_LABEL[sid] ?? sid)}</span></div>${riskRows(rows)}</section>`;
}

// ---------------------------------------------------------------- plain-language verdict (redesign)
// First a sentence a trader can act on; the codes and evidence stay in the panels below. Strategy
// evaluation, risk evaluation, eligibility and execution permission are shown as separate facts.
export function candidateVerdict(data) {
  const setup = data.setup ?? {};
  const [riskLabel] = riskStatusLabel(data.status, data.timeframe);
  const firstReason = data.rejection_reasons?.[0]?.reason ?? data.unverified?.[0]?.reason;
  let kind = "no-trade";
  let label = "NO_TRADE · a valid decision";
  let text;
  // Strategies 2-4: Phase 4's own ``strategy_candidate`` check says whether that strategy produced
  // a qualified candidate (the T6 outcome describes trend continuation only).
  const sid = STRATEGY_IDS.includes(setup.setup) ? setup.setup : riskStrategy();
  const other = sid !== DEFAULT_RISK_STRATEGY;
  const strategyCheck = other ? (data.validations?.data?.checks ?? []).find((c) => c.id === "strategy_candidate") : null;
  // DD-06: only the decision timeframe can yield an actionable opportunity; an RE status on a
  // research-only (or unconfirmed) timeframe is shown, but never as a candidate for review.
  const eligibility = timeframeEligibility(data.timeframe);
  const candidateFound = setup.t6_outcome && (other ? strategyCheck?.outcome === "passed" : setup.t6_outcome === "TRADE_CANDIDATE");
  if (setup.t6_outcome && candidateFound && eligibility !== "decision") {
    kind = "no-trade";
    label = "Research candidate · not decision-eligible";
    text = `${esc(other ? STRATEGY_LABEL[sid] : "Trend continuation")} on ${esc(data.symbol)} ${esc(data.timeframe)}: risk assessment <strong>${esc(riskLabel)}</strong>, recorded for research only. ${esc(data.timeframe)} cannot produce an actionable opportunity.`;
  } else if (!setup.t6_outcome) {
    kind = "unavailable";
    label = "Not evaluable";
    text = esc(firstReason ?? "The market analysis did not produce a result for this instrument.");
  } else if (other && strategyCheck?.outcome === "passed") {
    kind = "candidate";
    label = "Candidate for manual review";
    text = `${esc(STRATEGY_LABEL[sid])}: ${esc(data.direction ?? setup.direction ?? "")} ${esc(data.symbol)} on ${esc(data.timeframe)}: risk assessment <strong>${esc(riskLabel)}</strong>.${firstReason ? ` ${esc(firstReason)}` : ""} A proposal is not an order.`;
  } else if (other) {
    label = "No candidate · a valid decision";
    text = `No ${esc(STRATEGY_LABEL[sid].toLowerCase())} candidate on ${esc(data.symbol)} ${esc(data.timeframe)}: ${esc(strategyCheck?.detail ?? firstReason ?? "no qualified candidate")}. Waiting is a decision, not an error.`;
  } else if (setup.t6_outcome === "TRADE_CANDIDATE") {
    kind = "candidate";
    label = "Candidate for manual review";
    text = `${esc(data.direction ?? setup.direction ?? "")} ${esc(data.symbol)} on ${esc(data.timeframe)}: risk assessment <strong>${esc(riskLabel)}</strong>.${firstReason ? ` ${esc(firstReason)}` : ""} A proposal is not an order.`;
  } else {
    text = `No trade on ${esc(data.symbol)} ${esc(data.timeframe)}: the market analysis did not produce a candidate${setup.t6_rule ? ` (rule ${esc(setup.t6_rule)})` : ""}. Waiting is a decision, not an error.`;
  }
  const facts = [
    ["Strategy evaluation", other
      ? esc(`${STRATEGY_LABEL[sid]} · ${strategyCheck ? (strategyCheck.outcome === "passed" ? "qualified candidate" : "no qualified candidate") : "not reached"}`)
      : esc(setup.t6_outcome ? setup.t6_outcome.replaceAll("_", " ") : "not available")],
    ["Risk evaluation", esc(riskLabel)],
    ["Eligibility", eligibility !== "decision" ? `Not decision-eligible · ${esc(data.timeframe)} ${eligibility === "research" ? "is research-only" : "eligibility unconfirmed"}` : data.status === "APPROVED_FOR_MANUAL_REVIEW" ? "Eligible for manual review" : "Not eligible"],
    ["Execution permission", "Disabled · Johanna never places orders"],
  ];
  return `<div class="verdict ${kind}" id="candidate-verdict" data-verdict="${kind}"><span class="verdict-label">${esc(label)}</span><span class="verdict-text">${text}</span></div>
    <div class="metric-row candidate-facts" id="candidate-facts">${facts.map(([k, v]) => `<div class="metric"><span class="metric-label">${esc(k)}</span><span class="metric-value small">${v}</span></div>`).join("")}</div>`;
}

// The toggle event is asynchronous: a re-render landing between the click and the event would
// replace the element and lose the operator's choice, so the intent is recorded on the click.
document.addEventListener("click", (event) => {
  const summary = event.target.closest?.("#risk-details > summary");
  if (summary) state.risk.detailsOpen = !summary.parentElement.open;
});
document.addEventListener("toggle", (event) => {
  if (event.target?.id === "risk-details") state.risk.detailsOpen = event.target.open;
}, true);
