// Trading: evaluate the configured instruments, review ranked opportunities (with any Gemini
// contextual annotation, shadow-only), and decide on agent plans. Available in every mode; the
// mode only decides whether the agent prepares plans itself. Approving sends a plan through the
// execution gateway, which re-runs the Risk Engine and is refused at the execution boundary in
// this version -- the outcome is shown truthfully.
import { esc } from "../shared/format.js";
import { isAdmin } from "../shared/session.js";
import { confirmDialog, toast } from "../shared/ui.js";
import { control, loadControl } from "../shared/autonomy.js";
import { assessmentMarkup } from "../shared/ai_annotations.js";
import { chip, failure, list, num, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";
import { directionText, outcomeText, planText, reasonsText, riskText, strategyText } from "../shared/plain.js";

const PLAN_TONE = { PENDING_APPROVAL: "warn", EXECUTION_REFUSED: "", BLOCKED: "bad", REJECTED: "", WITHDRAWN: "", EXPIRED: "" };

function opportunityRow(row, ai, aiState) {
  const latest = (row.assessments || [])[0];
  const admin = isAdmin();
  const assess = admin && aiState === "ENABLED"
    ? `<button class="ghost-button small" type="button" data-ti-assess="${esc(row.candidate_id || row.opportunity_id)}">Contextual assessment</button>` : "";
  // Traders read plain words; administrators keep the engine's identifiers and reasons.
  const head = admin
    ? `${chip(row.direction || "—")}${chip(row.strategy_id || "—")}${chip(row.state || row.classification || "—", row.state === "REVIEW_MANUAL" ? "good" : "")}`
    : `${chip(directionText(row.direction))}${row.strategy_id ? chip(strategyText(row.strategy_id)) : ""}${chip(outcomeText(row.state || row.classification), row.state === "REVIEW_MANUAL" ? "good" : "")}`;
  const facts = admin
    ? `<span>Risk Engine <strong>${esc(row.re_status || "—")}</strong></span><span>Net reward:risk <strong>${num(row.net_reward_risk)}</strong></span><span>Timeframe <strong>${esc(row.timeframe || "—")}</strong></span>`
    : `<span>Risk check <strong>${esc(riskText(row.re_status))}</strong></span><span>Reward-to-risk <strong>${row.net_reward_risk == null ? "—" : `${num(row.net_reward_risk, 1)} : 1`}</strong></span><span>Chart <strong>${esc(row.timeframe || "—")}</strong></span>`;
  const reasons = admin ? list(row.reasons, "No reasons recorded.") : list(reasonsText(row.reasons), "No further detail.");
  return `<article class="opportunity" data-opportunity="${esc(row.opportunity_id)}">
    <div class="opportunity-head"><span class="rank">#${esc(row.rank)}</span><strong>${esc(row.symbol)}</strong>${head}</div>
    <div class="opportunity-facts">${facts}</div>
    ${reasons}
    ${latest ? assessmentMarkup(latest) : ai && admin ? '<p class="small muted">No contextual assessment. Absence of an assessment is not a positive signal.</p>' : ""}
    <div class="row-actions">${assess}<button class="ghost-button small" type="button" data-plan-note="${esc(row.opportunity_id)}" data-symbol="${esc(row.symbol)}" data-direction="${esc(row.direction)}">Plan in Notebook</button></div>
  </article>`;
}

function planRow(plan) {
  const p = plan.plan || {};
  const sub = plan.submission;
  const pending = plan.status === "PENDING_APPROVAL";
  return `<article class="plan" data-plan="${esc(plan.id)}">
    <div class="opportunity-head"><strong>${esc(plan.symbol)}</strong>${chip(isAdmin() ? plan.direction || "—" : directionText(plan.direction))}${chip(isAdmin() ? plan.status.replaceAll("_", " ") : planText(plan.status), PLAN_TONE[plan.status] ?? "")}<span class="small muted">${esc(plan.origin_mode)} · ${when(plan.created_at)}</span></div>
    <div class="opportunity-facts"><span>Entry <strong>${num(p.entry_price, 5)}</strong></span><span>Stop <strong>${num(p.stop_loss, 5)}</strong></span><span>Target <strong>${num(p.take_profit, 5)}</strong></span><span>Volume <strong>${p.volume ?? "—"}</strong></span><span>Risk <strong>${num(p.risk_amount)} ${esc(p.account_currency || "")}</strong></span><span>Valid until <strong>${when(p.valid_until_utc)}</strong></span></div>
    ${sub ? `<p class="small"><strong>${esc(sub.outcome.replaceAll("_", " "))}</strong> at ${esc(sub.stage)}: ${esc((sub.reasons || []).join("; "))}</p>` : ""}
    ${plan.decision_note ? `<p class="small muted">${esc(plan.decision_note)}</p>` : ""}
    ${pending && isAdmin() ? `<div class="row-actions"><button class="button primary small" type="button" data-plan-decide="approve" data-plan-id="${esc(plan.id)}">Approve</button><button class="ghost-button small" type="button" data-plan-decide="reject" data-plan-id="${esc(plan.id)}">Reject</button></div>` : ""}
    ${pending && !isAdmin() ? '<p class="small muted">Waiting for an administrator\'s decision.</p>' : ""}
  </article>`;
}

registerWorkspacePage("trading", {
  title: "Opportunities",
  subtitle: "Setups Johanna found in the markets, ranked, with the result of the risk checks",
  async load() {
    const [scan, plans, ai] = await Promise.all([wsGet("/control/scan"), wsGet("/control/plans"), wsGet("/ai/candidates")]);
    if (!control.state) await loadControl();
    return { scan: scan.payload?.scan, plans: plans.payload?.plans || [], ai: ai.ok ? ai.payload : null };
  },
  render({ scan, plans, ai }) {
    const s = control.state || {};
    const admin = isAdmin();
    const aiState = ai?.state;
    const byId = Object.fromEntries((ai?.candidates || []).map((c) => [c.opportunity_id, c]));
    const ranked = (scan?.ranked || []).map((row) => ({ ...row, ...(byId[row.opportunity_id] || {}) }));
    const scanButton = admin ? '<button class="button primary" type="button" data-trading-scan>Analyse markets now</button>' : "";
    const traderNote = admin ? "" : '<p class="small muted">Your administrator starts each analysis in this version.</p>';
    const pending = plans.filter((p) => p.status === "PENDING_APPROVAL").length;
    const lastResult = scan ? (admin ? esc(scan.final_decision?.state || "—") : esc(outcomeText(scan.final_decision?.state))) : "None yet";
    const summary = `<div class="kpi-grid">
      <div class="kpi"><small>Operating mode</small><strong>${esc(s.emergency_stop?.engaged ? "Stopped" : s.mode ? s.mode.charAt(0) + s.mode.slice(1).toLowerCase() : "—")}</strong><span>${s.agent_permissions?.prepare_trade_plans ? "Johanna prepares trade plans" : "You decide every trade"}</span></div>
      <div class="kpi"><small>Last analysis</small><strong>${lastResult}</strong><span>${scan ? when(scan.scanned_at) : "No analysis since Johanna started"}</span></div>
      <div class="kpi"><small>Plans waiting</small><strong>${pending}</strong><span>Need an administrator's approval</span></div>
      <div class="kpi"><small>Placing trades</small><strong>Not available</strong><span>You place trades yourself in MT5</span></div></div>`;
    const aiLine = ai && admin ? `<p class="small muted">Gemini Trading Intelligence: <strong>${esc(aiState || "—")}</strong> (${esc((ai.reason || "").replace(/\.$/, ""))}). Assessments are shadow-only annotations and never affect eligibility, ranking, sizing or execution.</p>` : "";
    const empty = scan
      ? `<div class="home-empty"><strong>No opportunities in the last analysis</strong><p>${esc((admin ? scan.final_decision?.reasons?.[0] : reasonsText(scan.final_decision?.reasons, 1)[0]) || "No trading setup met Johanna's rules.")}</p></div>`
      : `<div class="home-empty"><strong>No analysis yet</strong><p>Opportunities appear here after Johanna analyses the markets.</p></div>`;
    const opportunities = ranked.length ? ranked.map((row) => opportunityRow(row, ai, aiState)).join("") : empty;
    const reasons = admin && scan?.final_decision?.reasons?.length ? `<div class="notice"><strong>Final decision ${esc(scan.final_decision.state)}</strong>${list(scan.final_decision.reasons)}</div>` : "";
    const help = admin ? "" : '<p class="small muted">An opportunity is a setup that met Johanna\'s rules. It is not a trade instruction: check the risk result and decide for yourself.</p>';
    return `${summary}
      ${panel("Opportunities", `${scanButton}`, `${aiLine}${help}${traderNote}${reasons}<div class="opportunity-list">${opportunities}</div>`)}
      ${panel("Trade plans", `${plans.length} RECORDED`, plans.length ? `<div class="opportunity-list">${plans.map(planRow).join("")}</div>` : '<p class="muted">In Assisted or Autonomous mode Johanna prepares a trade plan when a setup passes every check. Plans wait for an administrator\'s approval.</p>')}`;
  },
});

document.addEventListener("click", async (event) => {
  const scan = event.target.closest("[data-trading-scan]");
  if (scan) {
    scan.disabled = true;
    scan.textContent = "Evaluating…";
    const result = await wsPost("/control/scan", {});
    if (!result.ok) toast(failure(result), { tone: "bad" });
    else toast(`Evaluation finished: ${result.payload.final_decision?.state}. ${result.payload.plans_created.length} plan(s) prepared.`);
    refreshWorkspacePage("trading");
    return;
  }
  const decide = event.target.closest("[data-plan-decide]");
  if (decide) {
    const approve = decide.dataset.planDecide === "approve";
    if (approve && !(await confirmDialog({ title: "Approve plan?", message: "The plan is re-checked by the Risk Engine now and passed to the execution boundary. In this version execution is disabled, so no order is sent; the outcome is recorded.", confirm: "Approve" }))) return;
    const result = await wsPost(`/control/plans/${decide.dataset.planId}/decision`, { decision: decide.dataset.planDecide });
    if (!result.ok) toast(failure(result), { tone: "bad" });
    else toast(`Plan ${result.payload.plan.status.replaceAll("_", " ").toLowerCase()}.`);
    refreshWorkspacePage("trading");
    return;
  }
  const assess = event.target.closest("[data-ti-assess]");
  if (assess) {
    assess.disabled = true;
    assess.textContent = "Assessing…";
    const result = await wsPost("/ai/assessments", { candidate_id: assess.dataset.tiAssess });
    if (!result.ok) toast(failure(result), { tone: "bad" });
    else toast(result.payload.status === "VALID" ? `Contextual assessment: ${result.payload.classification}` : `Assessment ${result.payload.status.replaceAll("_", " ").toLowerCase()}`);
    refreshWorkspacePage("trading");
  }
});
