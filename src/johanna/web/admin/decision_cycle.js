import { state } from "../shared/state.js";
import { esc, prefs } from "../shared/format.js";
import { RESEARCH_RISK_APPROVED, STRATEGY_IDS, STRATEGY_LABEL, STRATEGY_TAG, coordinatorStateLabel, eligibilityChip, ensureTimeframePolicy, roleEligibility } from "./strategies.js";

// ---------------------------------------------------------------- R-Phase 4/5 combined decision
// A minimal, read-only view of one explicitly requested opportunity cycle (POST
// /api/decision/cycle). Presentation only: every state, reason, classification and restriction
// comes verbatim from the backend's single final-decision resolver. Nothing is ranked, classified
// or decided here. The cycle runs once per click: there is no polling and no automatic loop.
// REVIEW_MANUAL means a human may review an RE-approved proposal; no order is ever placed.

export const DECISION_STATES = ["NO_TRADE", "WAIT", "REJECT", "REVIEW_MANUAL"];
const STATE_LABEL = { NO_TRADE: "NO TRADE", WAIT: "WAIT", REJECT: "REJECT", REVIEW_MANUAL: "REVIEW MANUAL · NOT AN ORDER" };
const STATE_CLASS = { NO_TRADE: "", WAIT: "warn", REJECT: "bad", REVIEW_MANUAL: "good" };
const CLASS_LABEL = {
  ACTIONABLE: "actionable",
  APPROVED_RESEARCH_ONLY: "RE approved · research-only timeframe",
  REJECTED_RESEARCH: "RE rejected · research",
  UNVERIFIED_RESEARCH: "RE unverified · research",
  CANDIDATE_ONLY: "candidate only · refused before RE",
};
const STATUS_LABEL = { qualified: "QUALIFIED", not_qualified: "NOT QUALIFIED", not_applicable: "NOT APPLICABLE", not_evaluable: "NOT EVALUABLE" };
// The timeframe policy comes from the backend (GET /api/decision/cycle status, held by
// strategies.js); nothing is assumed here. Without a confirmed policy no cycle can be requested.
const cyclePolicy = () => state.timeframePolicy?.policy ?? null;
export const researchTimeframes = () => cyclePolicy()?.research_timeframes ?? [];

// The members a click requests: the selected pair on the backend's decision timeframe, any other
// pairs ticked on the decision timeframe (Phase 7: simultaneous allocation is checked across
// them by the backend) and any research timeframes ticked (research-only). At most four: the
// backend refuses more and the refusal is shown.
export const CYCLE_PAIRS = ["EURUSD", "GBPUSD", "USDJPY"];
export const otherPairs = () => CYCLE_PAIRS.filter((p) => p !== prefs().selected_currency_pair);
export function cycleMembers() {
  const policy = cyclePolicy();
  if (!policy) return null;
  const pair = prefs().selected_currency_pair;
  const extra = otherPairs().filter((p) => (state.decisionCycle.pairs ?? []).includes(p));
  const research = researchTimeframes().filter((tf) => state.decisionCycle.research.includes(tf));
  return [
    { symbol: pair, timeframe: policy.decision_timeframe },
    ...extra.map((symbol) => ({ symbol, timeframe: policy.decision_timeframe })),
    ...research.map((timeframe) => ({ symbol: pair, timeframe })),
  ];
}

export function setCyclePair(pair, on) {
  if (!CYCLE_PAIRS.includes(pair)) return;
  const set = new Set(state.decisionCycle.pairs ?? []);
  if (on) set.add(pair); else set.delete(pair);
  state.decisionCycle.pairs = CYCLE_PAIRS.filter((p) => set.has(p));
}

export function setResearchTimeframe(tf, on) {
  if (!researchTimeframes().includes(tf)) return;
  const set = new Set(state.decisionCycle.research);
  if (on) set.add(tf); else set.delete(tf);
  state.decisionCycle.research = researchTimeframes().filter((t) => set.has(t));
}

export async function runDecisionCycle() {
  const dc = state.decisionCycle;
  if (dc.busy) return;
  await ensureTimeframePolicy();
  const members = cycleMembers();
  if (!members) {
    dc.error = { reason: "eligibility_unknown", message: "The timeframe policy could not be confirmed by the backend; no cycle was requested." };
    renderDecisionCycle();
    return;
  }
  const seq = ++dc.seq;
  dc.busy = true;
  dc.error = null;
  renderDecisionCycle();
  try {
    const response = await fetch("/api/decision/cycle", {
      method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ members }),
    });
    let payload = null;
    try { payload = await response.json(); } catch { payload = null; }
    if (seq !== dc.seq) return;
    if (!response.ok) dc.error = { reason: payload?.error || "request_failed", message: payload?.message || `Backend returned ${response.status}` };
    else if (!payload || typeof payload !== "object" || !payload.final_decision) dc.error = { reason: "malformed_response", message: "The backend sent an unexpected response." };
    else { dc.payload = payload; dc.receivedAt = Date.now(); }
  } catch {
    if (seq === dc.seq) dc.error = { reason: "backend_unreachable", message: "The Johanna backend did not answer." };
  } finally {
    if (seq === dc.seq) dc.busy = false;
    renderDecisionCycle();
  }
}

// M15-only completeness (DD-06): research incompleteness is shown separately and never blocks.
function completenessText(oset) {
  const c = oset.completeness;
  if (!c) return oset.complete ? "complete" : "incomplete";
  const research = (c.incomplete_research ?? []).length;
  const m15 = c.decision_members ? (c.decision_complete ? "M15 complete" : "M15 incomplete") : "no M15 member (research only)";
  return `${m15}${research ? ` · ${research} research member(s) incomplete (does not affect the decision)` : ""}`;
}

const list = (items, empty) => (items?.length ? items.map(esc).join(", ") : esc(empty));

const ALLOCATION_STATUS = {
  evaluated: "Evaluated together",
  not_evaluated: "Not evaluated (exposure not trusted)",
  unverified: "Not verified",
  no_candidates: "No approved M15 proposal to allocate",
};
// Phase 7: the backend's simultaneous-allocation summary, verbatim (nothing recomputed here).
function allocationMarkup(oset) {
  const a = oset.allocation;
  if (!a) return `<p class="analysis-muted" data-cycle-allocation="absent">Simultaneous allocation: not reported by the backend.</p>`;
  const groups = (a.groups ?? []).map((g) => `<li data-allocation-group="${esc(g.group)}" data-allocation-outcome="${esc(g.outcome)}"><strong>${esc(g.outcome.toUpperCase())}</strong> ${esc(g.symbols.join(", "))}${g.tied ? " (tied: decided together)" : ""} · ${esc(g.reason)}</li>`).join("");
  const t = a.totals;
  return `<div class="cycle-allocation" data-cycle-allocation="${esc(a.status)}">
    <h5>Simultaneous allocation (M15 proposals checked together)</h5>
    <p>${esc(ALLOCATION_STATUS[a.status] ?? a.status)}${a.reason ? ` · ${esc(a.reason)}` : ""}</p>
    ${groups ? `<ol class="allocation-groups">${groups}</ol>` : ""}
    ${t ? `<p class="analysis-muted" data-allocation-totals>Accepted risk ${esc(t.accepted_risk)} · daily used before ${esc(t.daily_used_before)} of ${esc(t.daily_limit)} · accepted margin ${esc(t.accepted_margin)} of free margin ${esc(t.free_margin_before)} · open before ${esc(t.open_before)}</p>` : ""}
    <p class="analysis-muted">Allocation can only reject or leave unverified; it never approves. Research timeframes are never allocated.</p>
  </div>`;
}

function enforcedLimitsText(exposure) {
  const l = exposure.enforced_limits;
  if (!l) return "—";
  return `max ${l.max_open_positions} open positions/orders incl. the proposal · ${l.max_currency_risk_pct}% per currency direction · ${l.max_correlated_risk_pct}% per correlated group (|ρ| ≥ ${l.correlation_threshold}, conservative 95% bound) · enforced by the Risk Engine (fixed policy; saved preferences are compared, never applied)`;
}

function memberMarkup(member) {
  const rows = (member.strategies ?? []).map((s) => {
    const id = s.strategy_id;
    const status = s.setup_status ?? "none";
    return `<tr data-cycle-strategy="${esc(id)}" data-cycle-member="${esc(`${member.symbol}:${member.timeframe}`)}"><td><span class="strategy-tag strategy-tag-${esc(id)}">${esc(STRATEGY_TAG[id] ?? id)}</span> ${esc(STRATEGY_LABEL[id] ?? id)}</td><td data-cycle-strategy-status="${esc(status)}">${esc(STATUS_LABEL[status] ?? status)}</td><td>${esc(s.direction ?? "—")}</td><td>${esc((s.reason_codes ?? []).join(", ") || "—")}</td><td>${esc(s.preferred ? (member.role === "decision" ? "preferred for RE" : "preferred in the research comparison (not actionable)") : s.deferred_reason ? `deferred · ${s.deferred_reason}` : "—")}</td></tr>`;
  }).join("");
  const missing = STRATEGY_IDS.filter((id) => !(member.strategies ?? []).some((s) => s.strategy_id === id));
  return `<div class="cycle-member" data-cycle-member-row="${esc(`${member.symbol}:${member.timeframe}`)}">
    <h5>${esc(member.symbol)} ${eligibilityChip(roleEligibility(member.role), member.timeframe)} · ${esc(member.status === "complete" ? `coordinator ${member.coordinator_state ? coordinatorStateLabel(member.coordinator_state, member.role !== "decision") : "—"}` : `incomplete: ${member.reason ?? "no reason given"}${member.role === "decision" ? " (M15 decision member: blocks actionable resolution)" : " (research only: recorded, does not affect the decision)"}`)}</h5>
    <div class="table-scroll"><table class="data-table"><thead><tr><th>Strategy</th><th>Status</th><th>Direction</th><th>Reasons</th><th>Standing</th></tr></thead><tbody>${rows}</tbody></table></div>
    ${missing.length ? `<p class="strategy-cautions" data-cycle-missing>No result for: ${esc(missing.map((id) => STRATEGY_LABEL[id]).join(", "))}</p>` : ""}
  </div>`;
}

function opportunityRows(payload) {
  const outcomes = Object.fromEntries((payload.final_decision.opportunities ?? []).map((o) => [o.opportunity_id, o]));
  const rows = (payload.opportunity_set?.opportunities ?? []).map((o) => {
    const outcome = outcomes[o.opportunity_id] ?? {};
    const restrictions = (outcome.restrictions ?? []).map((r) => `${r.code}: ${r.reason}`).join(" · ");
    const re = o.re ?? {};
    return `<tr data-cycle-opportunity="${esc(o.opportunity_id)}" data-classification="${esc(o.classification)}"><td><span class="strategy-tag strategy-tag-${esc(o.strategy_id)}">${esc(STRATEGY_TAG[o.strategy_id] ?? o.strategy_id)}</span> ${esc(o.symbol)} ${esc(o.direction)} ${eligibilityChip(o.decision_eligible_timeframe === true ? "decision" : o.decision_eligible_timeframe === false ? "research" : "unknown", o.timeframe)}</td><td>${esc(CLASS_LABEL[o.classification] ?? o.classification)}</td><td data-cycle-re-status="${esc(re.status ?? "")}">${esc(re.status === "APPROVED_FOR_MANUAL_REVIEW" && o.decision_eligible_timeframe !== true ? RESEARCH_RISK_APPROVED : re.status ?? "not assessed")}</td><td>${esc(re.net_reward_risk ?? "—")} / ${esc(re.gross_reward_risk ?? "—")}</td><td>${esc((o.exposure?.reasons ?? []).join("; ") || "—")}</td><td data-cycle-outcome="${esc(outcome.state ?? "")}">${esc(outcome.state ?? "—")}</td><td>${esc(restrictions || (o.classification_reasons ?? []).join("; ") || "—")}</td></tr>`;
  }).join("");
  return rows
    ? `<div class="table-scroll"><table class="data-table" id="cycle-opportunities"><thead><tr><th>Opportunity</th><th>Classification</th><th>RE status</th><th>Net / gross R:R</th><th>Exposure</th><th>Downstream</th><th>Reasons and restrictions</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : `<p class="analysis-muted" id="cycle-opportunities" data-empty>No strategy candidate qualified in this cycle.</p>`;
}

function resultMarkup(payload) {
  const d = payload.final_decision;
  const oset = payload.opportunity_set ?? {};
  const exposure = oset.exposure ?? {};
  const cal = payload.calendar?.snapshot ?? {};
  const journal = payload.journal ?? {};
  const ranking = (oset.ranking ?? []).map((g) => `<li>rank ${esc(g.rank)}${g.tied ? " (tie: no preference)" : ""}: ${esc(g.opportunity_ids.join(", "))}</li>`).join("");
  const links = oset.links ?? {};
  const linkItems = [
    ...(links.duplicates ?? []).map((g) => `<li data-cycle-link="duplicate">Duplicate: ${esc(g.opportunity_ids.join(", "))} · ${esc(g.note)}</li>`),
    ...(links.overlaps ?? []).map((g) => `<li data-cycle-link="overlap">Overlap ${esc(g.symbol)} ${esc(g.direction)} (${esc(g.timeframes.join(", "))}): ${esc(g.note)}</li>`),
    ...(links.conflicts ?? []).map((g) => `<li data-cycle-link="conflict">Conflict ${esc(g.symbol)} (${esc(g.timeframes.join(", "))}): ${esc(g.note)}</li>`),
  ].join("");
  return `<div class="cycle-result" data-cycle-id="${esc(payload.cycle_id)}">
    <p><span class="badge ${STATE_CLASS[d.state] ?? ""}" data-final-decision-state="${esc(d.state)}">${esc(STATE_LABEL[d.state] ?? d.state)}</span> <span class="analysis-muted">cycle ${esc(payload.cycle_id)} · ${esc(completenessText(oset))}${payload.idempotent_replay ? " · same cycle as before (recorded once)" : ""}</span></p>
    <p class="cycle-explanation" data-cycle-explanation>${esc(d.explanation)}</p>
    <ul class="cycle-reasons">${(d.reasons ?? []).map((r) => `<li data-reason-code="${esc(r.code)}"><strong>${esc(r.code)}</strong> ${esc(r.reason)}</li>`).join("")}</ul>
    <p data-cycle-agreement>Agreeing (M15): ${list(d.agreeing_strategies, "none")} · Conflicting (M15): ${list(d.conflicting_strategies, "none")}</p>
    ${(d.research_agreeing_strategies?.length || d.research_conflicting_strategies?.length) ? `<p class="analysis-muted" data-cycle-research-context>Research context (not agreement, not a veto): agreeing ${list(d.research_agreeing_strategies, "none")} · opposing ${list(d.research_conflicting_strategies, "none")}</p>` : ""}
    ${(d.research_notes ?? []).length ? `<ul class="cycle-research-notes" data-cycle-research-notes>${d.research_notes.map((n) => `<li data-research-note="${esc(n.code)}">${esc(n.reason)}</li>`).join("")}</ul>` : ""}
    ${d.state === "REVIEW_MANUAL" ? `<p class="cycle-review-note" data-review-not-order><strong>Manual review only.</strong> ${esc(d.note)}</p>` : ""}
    <h5>Opportunities (all kept, including rejected and unverified)</h5>${opportunityRows(payload)}
    ${allocationMarkup(oset)}
    ${ranking ? `<h5>Actionable ranking</h5><ol class="cycle-ranking">${ranking}</ol>` : `<p class="analysis-muted" data-cycle-ranking-empty>No actionable opportunity to rank.</p>`}
    ${linkItems ? `<h5>Duplicates, overlaps and conflicts (linked, never deleted)</h5><ul>${linkItems}</ul>` : ""}
    <h5>Four strategy decisions per member</h5>${(oset.members ?? []).map(memberMarkup).join("")}
    <dl class="strategy-facts cycle-facts">
      <dt>Exposure</dt><dd data-cycle-exposure="${esc(exposure.status ?? "")}">${esc(exposure.status ?? "—")} · ${esc(exposure.reason ?? "")}</dd>
      <dt>Exposure limits</dt><dd data-cycle-enforced-limits>${esc(enforcedLimitsText(exposure))}</dd>
      <dt>Calendar</dt><dd data-cycle-calendar="${esc(cal.status ?? "")}">${esc(cal.status ?? "—")}${cal.code ? ` · ${esc(cal.code)}` : ""}${cal.retrieved_at_utc ? ` · retrieved ${esc(cal.retrieved_at_utc)}` : ""}</dd>
      <dt>Journal</dt><dd data-cycle-journal="${esc(journal.status ?? "")}">${esc(journal.status ?? "—")}</dd>
      <dt>Execution</dt><dd>${esc(payload.execution ?? "DISABLED")}</dd>
    </dl>
  </div>`;
}

export function combinedDecisionMarkup() {
  const dc = state.decisionCycle;
  const policy = cyclePolicy();
  if (!policy) ensureTimeframePolicy().then((changed) => { if (changed) renderDecisionCycle(); });
  const pairBoxes = policy ? otherPairs().map((p) => `<label class="cycle-tf"><input type="checkbox" data-cycle-pair="${esc(p)}"${(dc.pairs ?? []).includes(p) ? " checked" : ""}> ${esc(p)} ${esc(policy.decision_timeframe)}</label>`).join(" ") : "";
  const boxes = researchTimeframes().map((tf) => `<label class="cycle-tf"><input type="checkbox" data-cycle-research="${esc(tf)}"${dc.research.includes(tf) ? " checked" : ""}> ${esc(tf)}</label>`).join(" ");
  const body = dc.error
    ? `<p class="error-state" data-cycle-error>${esc(dc.error.reason)}: ${esc(dc.error.message)}</p>${dc.payload ? resultMarkup(dc.payload) : ""}`
    : dc.payload ? resultMarkup(dc.payload)
      : `<p class="analysis-muted" data-cycle-empty>No decision cycle has been run in this session. A cycle runs only when you request it.</p>`;
  return `<section class="panel combined-decision" id="combined-decision"><div class="panel-head"><span class="panel-title">Combined decision</span><span class="panel-meta">READ-ONLY · NOT AN ORDER</span></div>
    <div class="combined-decision-body">
      <p class="analysis-muted">${policy ? `Runs once on request for ${esc(prefs().selected_currency_pair ?? "—")} on ${esc(policy.decision_timeframe)} (the only decision timeframe, as reported by the backend). Research timeframes are shown but cannot create or veto a decision.` : `<span data-cycle-policy-unknown>Timeframe eligibility is not confirmed by the backend: a cycle cannot be requested.</span>`} The risk engine stays the authority; this view can only keep or lower its outcome. Execution is disabled.</p>
      <div class="cycle-controls">${pairBoxes ? `Also on the decision timeframe: ${pairBoxes} · ` : ""}Research: ${boxes} <button class="button" type="button" data-decision-run ${dc.busy || !policy ? "disabled" : ""}>${dc.busy ? "Running…" : "Run decision cycle"}</button></div>
      <div id="combined-decision-result">${body}</div>
    </div></section>`;
}

export function renderDecisionCycle() {
  const root = document.querySelector("#combined-decision");
  if (root) root.outerHTML = combinedDecisionMarkup();
}
