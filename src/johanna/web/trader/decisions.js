import { hooks } from "../shared/hooks.js";
import { POLL, state } from "../shared/state.js";
import { emptyState, esc, pageHeading, pretty, reasonText, setInner, stampSeconds } from "../shared/format.js";
import { fetchJson, malformed } from "../shared/api.js";
import { aiAnnotationsSection } from "../shared/ai_annotations.js";
import { RESEARCH_RISK_APPROVED, STRATEGY_LABEL, STRATEGY_TAG, coordinatorStateLabel, eligibilityChip, ensureTimeframePolicy, notDecisionEligibleText, researchWording, timeframeEligibility } from "../admin/strategies.js";

// ---------------------------------------------------------------- decisions journal (P5.1)
// The #signals route shows the decision journal (label "Decisions"). Read-only: the five
// dimensions are shown separately, a candidate is never shown as approved or executed, and the
// request-time coverage disclosure is always visible.
export const DECISIONS_EXPIRE_MS = 65000;
export const decisionsActive = () => state.page === "signals" && !state.error;
export const decisionsInterval = () => POLL.decisionsMs;
export const decisionsExpired = () => !state.decisions.receivedAt || Date.now() - state.decisions.receivedAt > DECISIONS_EXPIRE_MS;
export const DIMENSION_TONE = { APPROVED: "verified", REJECTED: "invalid", UNVERIFIED: "unverified", NOT_EVALUATED: "not_applicable", NOT_APPROVED: "not_applicable", NONE: "not_applicable" };

// ``timeframe`` (optional): an APPROVED risk status or trade eligibility recorded on a research-only
// (or unconfirmed) timeframe is shown with research wording (DD-06). The recorded value is
// unchanged and stays in data-dimension-value.
export function dimensionChip(value, field, timeframe = null) {
  if (value === "APPROVED" && timeframe && researchWording(timeframe) && /risk|eligibility/.test(field)) {
    const text = /eligibility/.test(field) ? notDecisionEligibleText(timeframe) : RESEARCH_RISK_APPROVED;
    return `<span class="field-chip research" data-dimension="${esc(field)}" data-dimension-value="${esc(value)}" data-research-wording>${esc(text)}</span>`;
  }
  return `<span class="field-chip ${DIMENSION_TONE[value] ?? ""}" data-dimension="${esc(field)}" data-dimension-value="${esc(value)}">${esc(pretty(value))}</span>`;
}

export function journalStatusText(journal) {
  if (!journal) return "—";
  // A verified key is a prerequisite only.
  const hmac = journal.hmac_prerequisite === "verified"
    ? "HMAC prerequisite verified"
    : `HMAC prerequisite refused (key ${pretty(journal.key_status)})`;
  // B7.2: monitoring/reconciliation state is shown in the System Control Centre from the
  // monitoring service itself (not from the journal, which only stores its records).
  return `${pretty(journal.state)} · schema v${journal.schema_version} · ${hmac} · ${journal.captured ?? 0} captured this session · ${journal.capture_failures ?? 0} capture failures`;
}

export function decisionsContent() {
  const { payload, error } = state.decisions;
  if (!payload) {
    if (error) return `<section class="panel">${emptyState("Decision journal unavailable", `${error.message || reasonText(error.reason)}`, "error-state")}</section>`;
    return `<section class="panel">${emptyState("Loading", "Waiting for the decision journal.")}</section>`;
  }
  const stale = Boolean(error) || decisionsExpired();
  const rows = payload.decisions.map((d) => `<tr data-decision="${esc(d.id)}">
      <td>${esc(stampSeconds(d.last_seen_utc))}</td>
      <td data-col="market">${esc(d.symbol)} · ${esc(d.timeframe)} ${eligibilityChip(timeframeEligibility(d.timeframe))}</td>
      <td data-col="outcome">${esc(pretty(d.analysis_outcome))}${d.t6_rule ? ` · ${esc(d.t6_rule)}` : ""}</td>
      <td data-col="direction">${esc(d.market_direction)}</td>
      <td data-col="risk">${dimensionChip(d.risk_status, "risk", d.timeframe)}</td>
      <td data-col="eligibility">${dimensionChip(d.trade_eligibility, "eligibility", d.timeframe)}</td>
      <td data-col="execution">${dimensionChip(d.execution_status, "execution")}</td>
      <td class="num">${esc(d.observations)}</td>
      <td data-col="state">${esc(pretty(d.state))}</td>
      <td><button class="button small" type="button" data-decision-detail="${esc(d.id)}" aria-expanded="${state.decisions.detail?.id === d.id ? "true" : "false"}" title="Show the recorded strategy results, coordination and risk assessments">Details</button></td>
      <td><button class="button small" type="button" data-link-decision="${esc(d.id)}" data-link-symbol="${esc(d.broker_symbol || d.symbol)}" data-link-label="${esc(`${d.symbol} · ${d.timeframe} · ${pretty(d.analysis_outcome)}`)}" title="Link this decision to a trade you already recorded">Link to trade</button></td>
    </tr>`).join("");
  return `${stale ? `<div class="risk-stale" id="decisions-stale">Not current: last refreshed ${esc(stampSeconds(new Date(state.decisions.receivedAt).toISOString()))}${error ? ` · ${esc(error.message || reasonText(error.reason))}` : ""}.</div>` : ""}
    <div class="risk-banner" id="decisions-coverage">${esc(payload.coverage?.note ?? "")}</div>
    <div class="panel-note account-note" id="decisions-journal">Journal: ${esc(journalStatusText(payload.journal))}</div>
    <section class="panel"><div class="panel-head"><span class="panel-title">Recorded decisions</span><span class="panel-meta">ANALYSIS · RISK · ELIGIBILITY · EXECUTION (SEPARATE)</span></div>
      ${payload.decisions.length ? `<div class="table-scroll"><table class="data-table decisions-table" id="decisions-table"><thead><tr><th>Last seen</th><th>Market</th><th>Analysis outcome</th><th>Direction</th><th>Risk</th><th>Eligibility</th><th>Execution</th><th class="num">Seen</th><th>State</th><th>Recorded detail</th><th>Trade link</th></tr></thead><tbody>${rows}</tbody></table></div>`
        : emptyState("No decisions recorded yet", "Decisions are recorded when the application requests an analysis or a risk proposal.")}
    </section>
    <div class="panel-note account-note">A market-analysis candidate is not an approved trade. Eligibility is APPROVED only for a candidate whose latest risk assessment is APPROVED. Execution is MANUALLY RECORDED only while the decision is linked to a trade you recorded on Trade History; linking never creates a trade, and nothing here is broker-verified. Johanna places no orders.</div>`;
}

export function decisionsPage() {
  return `${pageHeading("Decision Log", "Recorded analysis decisions and risk assessments · read-only")}<div id="decision-link">${hooks.decisionLinkMarkup()}</div><div id="decision-detail">${decisionDetailMarkup()}</div><div id="decisions-content">${decisionsContent()}</div>`;
}

export function renderDecisions() {
  if (state.page !== "signals") return;
  setInner(document.querySelector("#decisions-content"), decisionsContent());
}

export async function refreshDecisions(poller) {
  const seq = ++state.decisions.seq;
  ensureTimeframePolicy().then((changed) => { if (changed) { renderDecisions(); renderDecisionDetail(); } });
  const result = await fetchJson("/api/journal/decisions?limit=50", poller, POLL.decisionsTimeoutMs);
  if (result.aborted || seq !== state.decisions.seq) return "aborted";
  const payload = result.payload;
  const error = result.error ?? (Array.isArray(payload?.decisions) && payload?.coverage ? null : malformed());
  if (error) {
    state.decisions.error = error;
  } else {
    state.decisions.payload = payload;
    state.decisions.receivedAt = Date.now();
    state.decisions.error = null;
  }
  renderDecisions();
  return !error;
}

// ---------------------------------------------------------------- decision detail (Phase 3 records)
// One decision's full journal record from GET /api/journal/decisions/{id}: the four strategies'
// own recorded results, the recorded coordination and every risk assessment, shown as recorded
// at request time. Read-only; nothing is recalculated, re-ranked or re-evaluated.
const label = (id) => STRATEGY_LABEL[id] ?? String(id ?? "—");
const list = (items) => (items.length ? `<ul class="risk-list">${items.map((item) => `<li>${item}</li>`).join("")}</ul>` : "");

function recordedStrategies(block) {
  if (!block || typeof block !== "object") return `<p class="freshness" data-detail-strategies="none">This decision has no four-strategy record.</p>`;
  if (block.status !== "available") return `<p class="freshness" data-detail-strategies="${esc(block.status ?? "unknown")}">Four-strategy suite ${esc(pretty(block.status ?? "unknown"))}${block.reason ? `: ${esc(block.reason)}` : ""}.</p>`;
  const rows = (block.results ?? []).map((r) => `<tr data-detail-strategy="${esc(r.strategy_id)}">
      <td><span class="strategy-tag strategy-tag-${esc(r.strategy_id)}">${esc(STRATEGY_TAG[r.strategy_id] ?? r.strategy_id)}</span> ${esc(label(r.strategy_id))}</td>
      <td>${esc(pretty(r.setup_status))}</td><td>${esc(r.direction ?? "none")}</td>
      <td>${esc((r.reason_codes ?? []).join(", ") || "—")}</td>
      <td>${esc(r.strategy_ref ?? r.strategy_version ?? "—")}</td>
      <td>${r.record_error ? `<span class="field-chip invalid">record error</span> ${esc(r.record_error)}` : "valid"}</td></tr>`).join("");
  return `<p class="freshness" data-detail-strategies="available">Recorded independently · ${esc(block.parameter_set ?? "")} · records ${block.records_valid ? "valid" : "NOT all valid"} · covers candles up to ${esc(stampSeconds(block.as_of_utc))}</p>
    ${rows ? `<div class="table-scroll"><table class="data-table" id="decision-detail-strategies"><thead><tr><th>Strategy</th><th>Status</th><th>Direction</th><th>Reasons</th><th>Version</th><th>Record</th></tr></thead><tbody>${rows}</tbody></table></div>` : emptyState("No strategy records", "The recorded suite holds no results.")}`;
}

function recordedCoordination(c, research = false) {
  if (!c || typeof c !== "object") return `<p class="freshness" data-detail-coordination="none">No coordination recorded.</p>`;
  const deferred = (c.deferred ?? []).map((d) => `${esc(label(d?.strategy_id))}: ${esc(d?.reason ?? "")}`);
  const duplicates = (c.duplicates ?? []).map((d) => `duplicate: ${esc((d?.strategies ?? []).map(label).join(", "))}${d?.note ? ` · ${esc(d.note)}` : ""}`);
  const ranking = (c.ranking ?? []).map((r, i) => `${i + 1}. ${esc(label(r?.strategy_id))}`).join(" · ");
  return `<div class="info-list" data-detail-coordination="${esc(c.final_state ?? "")}">
      <div class="info-row"><span>Coordinated state</span><strong>${esc(research ? coordinatorStateLabel(c.final_state, true) : pretty(c.final_state))}</strong></div>
      <div class="info-row"><span>Preferred</span><strong>${esc(c.preferred ? label(c.preferred) : "none")}</strong></div>
      <div class="info-row"><span>Agreement</span><strong>${esc(pretty(c.agreement))}</strong></div>
      <div class="info-row"><span>Candidates</span><strong>${esc((c.candidates ?? []).map(label).join(", ") || "none")}</strong></div>
      <div class="info-row"><span>Ranking</span><strong>${ranking || "—"}</strong></div></div>
    ${list((c.reasons ?? []).map(esc))}${list([...deferred.map((d) => `deferred · ${d}`), ...duplicates])}`;
}

function recordedAssessments(assessments, timeframe = null) {
  if (!assessments?.length) return `<p class="freshness" data-detail-risk="none">No risk assessment recorded for this decision.</p>`;
  return assessments.map((a) => {
    const e = a.risk_evidence ?? {};
    const auth = e.strategy_authorisation;
    const ids = (items) => (items ?? []).map((x) => `${esc(pretty(x?.area))} · ${esc(x?.id ?? "")}`);
    return `<div class="info-list" data-detail-risk="${esc(a.risk_status)}">
        <div class="info-row"><span>Risk status</span><strong>${dimensionChip(a.risk_status, "detail-risk", timeframe)} <small>Phase 4: ${esc(pretty(a.phase4_status_raw))}</small></strong></div>
        <div class="info-row"><span>Evaluated</span><strong>${esc(stampSeconds(a.evaluated_at_utc))} · seen ${esc(a.observations)}</strong></div>
        <div class="info-row"><span>Strategy authorisation</span><strong>${auth ? esc(`${label(auth.strategy_id)} · ${auth.authorised ? "authorised" : "not authorised"} · ${timeframe && researchWording(timeframe) ? coordinatorStateLabel(auth.coordinator_state, true) : pretty(auth.coordinator_state)}${auth.reason ? ` · ${auth.reason}` : ""}`) : "not recorded"}</strong></div>
        <div class="info-row"><span>Reward : risk (gross / net)</span><strong>${esc(typeof e.gross_reward_risk === "number" ? `1 : ${e.gross_reward_risk.toFixed(2)}` : "—")} / ${esc(pretty(e.net_reward_risk_status))}</strong></div></div>
      ${(e.rejections ?? []).length ? `<h5>Rejections</h5>${list(ids(e.rejections))}` : ""}
      ${(e.unverified ?? []).length ? `<h5>Unverified</h5>${list(ids(e.unverified))}` : ""}`;
  }).join("");
}

export function decisionDetailMarkup() {
  const detail = state.decisions.detail;
  if (!detail) return "";
  const close = `<button class="button small" type="button" data-decision-detail-close>Close</button>`;
  const head = (meta) => `<div class="panel-head"><span class="panel-title">Recorded decision</span><span class="panel-meta">${meta}</span>${close}</div>`;
  if (detail.loading) return `<section class="panel" id="decision-detail-panel">${head(esc(detail.id))}${emptyState("Loading", "Reading the recorded decision.")}</section>`;
  if (detail.error) return `<section class="panel" id="decision-detail-panel">${head(esc(detail.id))}${emptyState("Decision unavailable", detail.error.message || reasonText(detail.error.reason), "error-state")}</section>`;
  const d = detail.payload.decision;
  const t6 = d.t6_evidence ?? {};
  return `<section class="panel" id="decision-detail-panel" data-detail-id="${esc(d.id)}">${head(`${esc(d.symbol)} · ${esc(d.timeframe)} · ${esc(pretty(d.state))} ${eligibilityChip(timeframeEligibility(d.timeframe), d.timeframe)}`)}
    <div class="info-list">
      <div class="info-row"><span>Analysis outcome</span><strong data-detail-outcome="${esc(d.analysis_outcome)}">${esc(pretty(d.analysis_outcome))}${d.t6_rule ? ` · rule ${esc(d.t6_rule)}` : ""}</strong></div>
      <div class="info-row"><span>Covers candles up to</span><strong>${esc(stampSeconds(d.as_of_utc))}</strong></div>
      <div class="info-row"><span>Evaluated</span><strong>${esc(stampSeconds(d.evaluated_at_utc))}</strong></div>
      <div class="info-row"><span>Snapshot</span><strong>${esc(d.snapshot_id ?? "—")}</strong></div>
      <div class="info-row"><span>Data window</span><strong>${esc(pretty(t6.validation_verdict))} · ${esc(pretty(t6.analysis_status))}</strong></div></div>
    <h4>Four strategies (as recorded)</h4>${recordedStrategies(t6.strategies)}
    <h4>Coordinated assessment (as recorded)</h4>${recordedCoordination(t6.strategies?.coordination, researchWording(d.timeframe))}
    <h4>Risk assessments</h4>${recordedAssessments(d.risk_assessments, d.timeframe)}
    <div class="panel-note account-note">Recorded at request time; read-only. A recorded candidate is not an approved trade, and nothing here was executed.</div></section>
    ${decisionAnnotations(d)}`;
}

// AI assessments recorded for this decision's instrument while it was being observed (one hour
// either side). Matched by symbol and time: the window is stated with the results.
const HOUR_MS = 3600 * 1000;
const shifted = (iso, ms) => {
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : new Date(t + ms).toISOString();
};
function decisionAnnotations(d) {
  const start = d.first_seen_utc || d.evaluated_at_utc || d.as_of_utc;
  const end = d.last_seen_utc || start;
  const since = start ? shifted(start, -HOUR_MS) : null;
  const until = end ? shifted(end, HOUR_MS) : null;
  const note = since && until
    ? `for ${d.symbol} between ${stampSeconds(since)} and ${stampSeconds(until)} (this decision's observation period, one hour either side)`
    : `for ${d.symbol} (no observation time recorded: any time)`;
  return aiAnnotationsSection(`decision:${d.id}`, { symbols: [d.broker_symbol, d.symbol], since, until }, note);
}

export function renderDecisionDetail() {
  if (state.page !== "signals") return;
  setInner(document.querySelector("#decision-detail"), decisionDetailMarkup());
  document.querySelectorAll("[data-decision-detail]").forEach((button) => button.setAttribute("aria-expanded", String(state.decisions.detail?.id === button.dataset.decisionDetail)));
}

export function closeDecisionDetail() {
  state.decisions.detail = null;
  renderDecisionDetail();
}

export async function openDecisionDetail(id) {
  if (state.decisions.detail?.id === id && !state.decisions.detail.error) return closeDecisionDetail();
  const seq = ++state.decisions.detailSeq;
  state.decisions.detail = { id, loading: true };
  renderDecisionDetail();
  const result = await fetchJson(`/api/journal/decisions/${encodeURIComponent(id)}`, {}, POLL.decisionsTimeoutMs);
  if (seq !== state.decisions.detailSeq || state.decisions.detail?.id !== id) return;
  const payload = result.payload;
  const error = result.aborted ? { reason: "aborted", message: "The request was cancelled." } : result.error ?? (payload?.decision?.id === id ? null : malformed());
  state.decisions.detail = error ? { id, error } : { id, payload };
  renderDecisionDetail();
  document.querySelector("#decision-detail-panel")?.scrollIntoView?.({ block: "nearest" });
}
