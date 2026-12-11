import { state } from "../shared/state.js";
import { esc } from "../shared/format.js";
import { fetchJson } from "../shared/api.js";

// Local formatting (same conventions as analysis.js; kept here so the module graph stays acyclic).
const humanize = (value) => (value == null ? "—" : String(value).replaceAll("_", " "));
const analysisValue = (value) => (typeof value === "number" && Number.isFinite(value)
  ? value.toLocaleString("en-US", { maximumFractionDigits: 5, useGrouping: false })
  : value == null ? "—" : String(value));

// ---------------------------------------------------------------- four-strategy view
// Presentation only: every value comes from envelope.strategies (the backend's four-strategy
// suite and its coordinated assessment). Nothing is calculated, inferred or classified here.

export const STRATEGIES = [
  ["trend_continuation", "Trend continuation", "TC", "--accent"],
  ["breakout_retest", "Breakout and retest", "BR", "--amber"],
  ["range_reversal", "Range reversal", "RR", "--green"],
  ["liquidity_sweep_reversal", "Liquidity sweep and reversal", "LS", "--red"],
];
export const STRATEGY_IDS = STRATEGIES.map(([id]) => id);
export const STRATEGY_LABEL = Object.fromEntries(STRATEGIES.map(([id, name]) => [id, name]));
export const STRATEGY_TAG = Object.fromEntries(STRATEGIES.map(([id, , tag]) => [id, tag]));
export const STRATEGY_COLOR = Object.fromEntries(STRATEGIES.map(([id, , , color]) => [id, color]));
export const STRATEGY_FILTER_KEY = "johanna.chart.strategyFilter.v1";
export const STRATEGY_FILTER_OPTIONS = [["all", "All strategies"], ...STRATEGIES.map(([id, name]) => [id, name])];

// Which strategies each existing annotation layer serves (from the implemented strategy logic):
// EMAs, the pullback window and the TC3/TC4/TC5 markers are trend-continuation evidence; swings
// and support/resistance zones feed every strategy's structure; the status label and the last
// analysed candle are market-wide context (always shown). The existing tickboxes are unchanged:
// a layer is drawn only when its tickbox is on AND the strategy filter allows it.
const ALL = STRATEGY_IDS;
export const ANNOTATION_STRATEGIES = {
  ema20: ["trend_continuation"],
  ema50: ["trend_continuation"],
  ema200: ["trend_continuation"],
  swingHighs: ALL,
  swingLows: ALL,
  decisionPivots: ["trend_continuation", "liquidity_sweep_reversal"],
  supportZones: ALL,
  resistanceZones: ALL,
  containsZones: ALL,
  pullback: ["trend_continuation"],
  tc3: ["trend_continuation"],
  tc4: ["trend_continuation"],
  tc5: ["trend_continuation"],
  tc4Outline: ["trend_continuation"],
  statusLabel: "context",
  endpointMarker: "context",
};

export function strategyFilter() {
  if (state.overlay.strategyFilter) return state.overlay.strategyFilter;
  let value = "all";
  try {
    const stored = window.localStorage.getItem(STRATEGY_FILTER_KEY);
    if (stored && STRATEGY_FILTER_OPTIONS.some(([id]) => id === stored)) value = stored;
  } catch {
    // storage unavailable: the filter works for this session only
  }
  state.overlay.strategyFilter = value;
  return value;
}

// The strategy filter never touches the annotation tickbox preferences.
export function setStrategyFilter(value, redraw) {
  if (!STRATEGY_FILTER_OPTIONS.some(([id]) => id === value)) return;
  state.overlay.strategyFilter = value;
  try {
    window.localStorage.setItem(STRATEGY_FILTER_KEY, value);
  } catch {
    // keep working for this session
  }
  document.querySelectorAll("[data-strategy-filter]").forEach((select) => { select.value = value; });
  if (redraw) redraw();
}

// Does the strategy filter allow this existing annotation layer? ("all" allows everything.)
export function layerAllowed(key, filter = strategyFilter()) {
  if (filter === "all") return true;
  const serves = ANNOTATION_STRATEGIES[key];
  return serves === "context" || (Array.isArray(serves) && serves.includes(filter));
}

export function strategyFilterMarkup() {
  const current = strategyFilter();
  const options = STRATEGY_FILTER_OPTIONS.map(([id, label]) => `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(label)}</option>`).join("");
  return `<label class="strategy-filter" title="Show the chart annotations relevant to one strategy. The Annotations tickboxes are unchanged.">Strategy <select data-strategy-filter aria-label="Strategy annotation filter">${options}</select></label>`;
}

// Why the strategies block cannot be used with this analysis (null when it can).
export function strategiesProblem(envelope) {
  const block = envelope?.strategies;
  if (!block || typeof block !== "object") return "no four-strategy suite in this analysis";
  if (block.status !== "available") return `four-strategy suite ${block.status ?? "missing"}${block.reason ? `: ${block.reason}` : ""}`;
  const suite = block.suite;
  const result = envelope.result ?? {};
  if (!suite || typeof suite !== "object" || typeof suite.results !== "object") return "four-strategy suite malformed";
  if (suite.snapshot_id !== result.inputs?.snapshot_id) return "strategy suite snapshot differs from the analysis";
  if (suite.as_of_utc !== result.as_of_utc) return "strategy suite as-of time differs from the analysis";
  return null;
}

const finite = (value) => typeof value === "number" && Number.isFinite(value);

// Validate one backend annotation and map its times onto chart candles (exact, in-window).
// Returns { annotation } or { reason }. Nothing is repaired or invented.
export function mapStrategyAnnotation(item, at) {
  if (!item || typeof item !== "object") return { reason: "invalid annotation record" };
  const owners = Array.isArray(item.strategies) ? item.strategies.filter((id) => STRATEGY_IDS.includes(id)) : [];
  if (!owners.length) return { reason: "annotation without a known strategy" };
  const base = { kind: item.kind, label: typeof item.label === "string" ? item.label : item.kind, role: item.role ?? null, strategies: owners };
  if (item.kind === "zone") {
    if (!finite(item.low) || !finite(item.high) || item.low > item.high) return { reason: "invalid zone boundaries" };
    return { annotation: { ...base, low: item.low, high: item.high, from: item.from_t ? at(item.from_t) : null } };
  }
  if (item.kind === "line") {
    if (!finite(item.price)) return { reason: "invalid line price" };
    return { annotation: { ...base, price: item.price, from: item.from_t ? at(item.from_t) : null } };
  }
  if (item.kind === "marker") {
    const index = at(item.t);
    if (index == null) return { reason: "marker candle outside the window or not on the chart" };
    if (!finite(item.price)) return { reason: "invalid marker price" };
    return { annotation: { ...base, index, t: item.t, price: item.price } };
  }
  if (item.kind === "region") {
    const from = at(item.from_t), to = at(item.to_t);
    if (from == null || to == null || from > to) return { reason: "region candles outside the window or not on the chart" };
    return { annotation: { ...base, from, to } };
  }
  return { reason: `unknown annotation kind ${item.kind}` };
}

// The strategy-evidence layer of the overlay model (pure).
export function strategyLayer(envelope, at) {
  const problem = strategiesProblem(envelope);
  if (problem) return { annotations: [], skipped: [{ kind: "strategies", reason: problem }] };
  const annotations = [];
  const skipped = [];
  for (const id of STRATEGY_IDS) {
    const result = envelope.strategies.suite.results[id];
    for (const item of result?.annotations ?? []) {
      const mapped = mapStrategyAnnotation(item, at);
      if (mapped.annotation) annotations.push(mapped.annotation);
      else skipped.push({ kind: "strategy_annotation", name: `${STRATEGY_TAG[id]} ${item?.label ?? ""}`.trim(), reason: mapped.reason });
    }
  }
  return { annotations, skipped };
}

export const annotationVisible = (annotation, filter = strategyFilter()) => filter === "all" || annotation.strategies.includes(filter);

// ---------------------------------------------------------------- timeframe eligibility (DD-06)
// Which timeframe may produce an actionable decision comes from the backend: the read-only status
// of GET /api/decision/cycle (``decision_timeframe``, ``research_timeframes``; no evaluation is
// run). Presentation only: a strategy's own result (e.g. QUALIFIED) is never changed. Until the
// backend confirms the policy, nothing is shown as decision-eligible ("unknown", handled as
// research).
export const ELIGIBILITY_LABEL = { decision: "DECISION ELIGIBLE", research: "RESEARCH ONLY", unknown: "ELIGIBILITY UNKNOWN" };
const POLICY_RETRY_MS = 60000;
let policyRequest = null;

export function timeframeEligibility(timeframe) {
  const policy = state.timeframePolicy?.policy;
  if (!policy) return "unknown";
  if (timeframe === policy.decision_timeframe) return "decision";
  if (policy.research_timeframes.includes(timeframe)) return "research";
  return "unknown";
}
// The backend's own per-member role (decision cycle) mapped onto the same three kinds.
export const roleEligibility = (role) => (role === "decision" ? "decision" : role === "research_only" ? "research" : "unknown");

export function eligibilityChip(kind, timeframe) {
  return `<span class="eligibility-chip eligibility-${esc(kind)}" data-eligibility="${esc(kind)}"${timeframe ? ` data-eligibility-timeframe="${esc(timeframe)}"` : ""}>${timeframe ? `${esc(timeframe)} · ` : ""}${esc(ELIGIBILITY_LABEL[kind] ?? ELIGIBILITY_LABEL.unknown)}</span>`;
}

export function eligibilityExplanation(kind, timeframe) {
  const decisionTf = state.timeframePolicy?.policy?.decision_timeframe;
  if (kind === "decision") return `${timeframe} is the decision timeframe. QUALIFIED is a technical strategy result, not an approval: an actionable opportunity still needs Risk Engine approval and the combined decision. Johanna places no orders.`;
  if (kind === "research") return `${timeframe} is research-only. QUALIFIED here describes the research evaluation only: this timeframe cannot produce, rank or veto an actionable decision. Only ${decisionTf} is decision-eligible.`;
  const why = state.timeframePolicy?.error?.message;
  return `Timeframe eligibility could not be confirmed by the backend${why ? ` (${why})` : ""}. Treat this evaluation as research only.`;
}

// Research wording (DD-06). An RE approval or a coordinator "candidate for Phase 4 review" on a
// research-only (or unconfirmed) timeframe is presented with research wording. The underlying
// status is never changed; only its presentation (raw values stay in data-* attributes).
export const RESEARCH_RISK_APPROVED = "Risk assessment: approved for research review";
export const RESEARCH_COORDINATOR_CANDIDATE = "Research candidate · not decision-eligible";
export function notDecisionEligibleText(timeframe) {
  const kind = timeframeEligibility(timeframe);
  return kind === "research" ? `Not decision-eligible — ${timeframe} is research only` : "Not decision-eligible — eligibility unconfirmed";
}
// True when an approval or candidate on ``timeframe`` must use research wording.
export const researchWording = (timeframe) => timeframeEligibility(timeframe) !== "decision";

export function eligibilityBanner(timeframe) {
  const kind = timeframeEligibility(timeframe);
  return `<div class="eligibility-banner eligibility-${esc(kind)}" data-eligibility-banner="${esc(kind)}">${eligibilityChip(kind, timeframe)}<span>${esc(eligibilityExplanation(kind, timeframe))}</span></div>`;
}

// Load the policy once (and again only after a failure, at most once a minute). Resolves true
// when the shown eligibility may have changed, so the caller can re-render.
export function ensureTimeframePolicy() {
  const current = state.timeframePolicy;
  if (current?.policy) return Promise.resolve(false);
  if (policyRequest) return policyRequest;
  if (current?.error && Date.now() - current.at < POLICY_RETRY_MS) return Promise.resolve(false);
  policyRequest = fetchJson("/api/decision/cycle", {}, 15000).then((result) => {
    const status = result.payload?.status;
    const valid = typeof status?.decision_timeframe === "string" && Array.isArray(status?.research_timeframes)
      && status.research_timeframes.every((tf) => typeof tf === "string") && !status.research_timeframes.includes(status.decision_timeframe);
    state.timeframePolicy = valid
      ? { policy: { decision_timeframe: status.decision_timeframe, research_timeframes: [...status.research_timeframes] }, at: Date.now() }
      : { error: result.error ?? { reason: "malformed_response", message: "the timeframe policy was not in the response" }, at: Date.now() };
    return true;
  }).finally(() => { policyRequest = null; });
  return policyRequest;
}

// ---------------------------------------------------------------- panel
const STATUS_CLASS = { qualified: "good", not_qualified: "", not_applicable: "warn", not_evaluable: "bad" };
const STATUS_LABEL = { qualified: "QUALIFIED", not_qualified: "NOT QUALIFIED", not_applicable: "NOT APPLICABLE", not_evaluable: "NOT EVALUABLE" };
const RESULT_CLASS = { pass: "good", fail: "bad", unavailable: "warn", not_applicable: "" };
const FINAL_LABEL = {
  NOT_EVALUABLE: "NOT EVALUABLE",
  EVALUATION_INCOMPLETE: "EVALUATION INCOMPLETE",
  NO_CANDIDATE: "NO CANDIDATE",
  CONFLICT_NO_PREFERENCE: "CONFLICT · NO PREFERENCE",
  CANDIDATES_TIED: "TIED · NO PREFERENCE",
  BELOW_ESTIMATED_MINIMUM: "BELOW ESTIMATED MINIMUM",
  CANDIDATE_FOR_PHASE4_REVIEW: "CANDIDATE FOR PHASE 4 REVIEW",
};

// The coordinator's final state as shown; on a research timeframe a Phase 4 candidate is labelled
// as a research candidate (the recorded state is unchanged).
export function coordinatorStateLabel(value, research = false) {
  if (research && value === "CANDIDATE_FOR_PHASE4_REVIEW") return RESEARCH_COORDINATOR_CANDIDATE.toUpperCase();
  return FINAL_LABEL[value] ?? value ?? "—";
}

function relation(id, coordination, research = false) {
  if (!coordination || !(coordination.candidates ?? []).includes(id)) return null;
  if (coordination.preferred === id) return research ? "preferred in the research comparison (not actionable)" : "preferred candidate (Phase 4 still decides)";
  const deferred = (coordination.deferred ?? []).find((d) => d.strategy_id === id);
  const agreement = coordination.agreement === "conflicting" ? "conflicts with an opposing candidate" : coordination.agreement === "agreeing" ? "agrees with another candidate" : "single candidate";
  return deferred ? `${agreement}; deferred: ${deferred.reason}` : agreement;
}

const FINAL_CLASS = { CANDIDATE_FOR_PHASE4_REVIEW: "good", CONFLICT_NO_PREFERENCE: "bad", EVALUATION_INCOMPLETE: "bad", NOT_EVALUABLE: "warn" };
const tag = (id) => STRATEGY_TAG[id] ?? String(id);
const names = (ids) => (ids ?? []).map((id) => STRATEGY_LABEL[id] ?? String(id)).join(", ");

// The coordinator's own structural reward:risk estimate for a candidate (coordination.estimates).
// Shown verbatim; Phase 4 alone constructs and verifies the trade.
export function estimateText(estimate) {
  if (!estimate || typeof estimate !== "object") return "—";
  if (estimate.available !== true) return `not available · ${estimate.reason ?? "no reason given"}`;
  if (typeof estimate.ratio !== "number" || !Number.isFinite(estimate.ratio)) return `no ratio · ${estimate.reason ?? "no reason given"}`;
  const minimum = typeof estimate.minimum === "number" ? ` (minimum ${analysisValue(estimate.minimum)})` : "";
  return `1 : ${estimate.ratio.toFixed(2)} · ${estimate.meets_minimum ? "meets" : "below"} the Phase 4 minimum${minimum} · estimate before spread and costs`;
}

function levelText(level) {
  if (!level) return "—";
  return `${analysisValue(level.low)}–${analysisValue(level.high)} · strength ${level.strength ?? "?"}`;
}

export function strategyCardMarkup(id, result, coordination, { drawer = false, eligibility = null, timeframe = null } = {}) {
  const status = result?.setup_status ?? "not_evaluable";
  const research = eligibility != null && eligibility !== "decision";
  const checks = (result?.evidence ?? []).map((e) => `<li class="strategy-check"><span class="badge ${RESULT_CLASS[e.result] ?? ""}">${esc((e.result ?? "?").toUpperCase())}</span> ${esc(e.id ?? "")}${e.direction ? ` (${esc(e.direction)})` : ""}${e.detail ? ` · ${esc(e.detail)}` : ""}</li>`).join("");
  const rel = relation(id, coordination, research);
  return `<article class="strategy-card" data-strategy-card="${esc(id)}">
    <header><span class="strategy-tag strategy-tag-${esc(id)}">${esc(STRATEGY_TAG[id])}</span> <strong>${esc(STRATEGY_LABEL[id])}</strong> <span class="badge ${STATUS_CLASS[status] ?? ""}" data-strategy-status="${esc(status)}">${esc(STATUS_LABEL[status] ?? status)}</span>${research ? ` ${eligibilityChip(eligibility, timeframe)}` : ""}</header>
    <p class="strategy-summary">${esc(result?.summary ?? "No result.")}</p>
    <dl class="strategy-facts">
      <dt>Applicable</dt><dd>${esc(result?.applicability?.applicable == null ? "unknown" : result.applicability.applicable ? "yes" : "no")}${result?.applicability?.reason ? ` · ${esc(result.applicability.reason)}` : ""}</dd>
      <dt>Direction</dt><dd>${esc(result?.direction ? humanize(result.direction) : "none")}</dd>
      <dt>Structure reference</dt><dd>${esc(result?.structure_reference ? `${result.structure_reference.kind} ${analysisValue(result.structure_reference.price)}` : "—")}</dd>
      <dt>Selected level</dt><dd>${esc(levelText(result?.selected_level))}</dd>
      <dt>Reasons</dt><dd>${esc((result?.reason_codes ?? []).join(", ") || "—")}</dd>
      <dt>Relation</dt><dd>${esc(rel ?? "not a candidate")}</dd>
      <dt>Est. reward:risk</dt><dd data-strategy-estimate="${esc(id)}">${esc(rel ? estimateText(coordination?.estimates?.[id]) : "not a candidate")}</dd>
      <dt>Parameters</dt><dd>${esc(result?.parameter_status ?? "—")}</dd>
      <dt>Version</dt><dd data-strategy-version="${esc(id)}">${esc(result?.strategy_ref ?? "—")}</dd>
    </dl>
    ${(result?.cautions ?? []).length ? `<p class="strategy-cautions">Cautions: ${esc(result.cautions.join("; "))}</p>` : ""}
    <details class="strategy-checks"><summary>Conditions (${(result?.evidence ?? []).length})</summary><ul>${checks}</ul></details>
    ${drawer ? `<button class="text-link" type="button" data-strategy-drawer="${esc(id)}">View all evidence</button>` : ""}
  </article>`;
}

// The coordinator's comparison, verbatim from envelope.strategies.coordination: evaluation
// integrity, directions and agreement, every candidate (ranked or not) with its estimate and its
// preferred/deferred status, overlaps, duplicates and the ranking criteria. Nothing is re-ranked.
export function coordinationDetailMarkup(coordination, { research = false } = {}) {
  if (!coordination || typeof coordination !== "object") return `<p class="analysis-muted" data-coordination-missing>No coordinated assessment in this analysis.</p>`;
  const integrity = coordination.evaluation_integrity;
  const defects = Array.isArray(integrity?.defects) ? integrity.defects : [];
  const integrityLine = !integrity || typeof integrity !== "object"
    ? `<p class="strategy-cautions" data-integrity="unknown">Evaluation integrity not reported.</p>`
    : defects.length || integrity.complete !== true
      ? `<div class="strategy-cautions" data-integrity="incomplete"><strong>Evaluation incomplete:</strong> ${defects.length ? `<ul>${defects.map((d) => `<li>${esc(tag(d?.strategy_id))}: ${esc(d?.reason ?? "no reason given")}</li>`).join("")}</ul>` : "no defect detail reported."}</div>`
      : `<p class="analysis-muted" data-integrity="complete">All four results were reliably evaluated.</p>`;
  const directions = coordination.directions ?? {};
  const directionOf = (id) => ((directions.bullish ?? []).includes(id) ? "bullish" : (directions.bearish ?? []).includes(id) ? "bearish" : "—");
  const ranking = Array.isArray(coordination.ranking) ? coordination.ranking : [];
  const candidates = Array.isArray(coordination.candidates) ? coordination.candidates : [];
  const ordered = [...ranking.map((row) => row?.strategy_id), ...candidates.filter((id) => !ranking.some((row) => row?.strategy_id === id))];
  const deferred = Array.isArray(coordination.deferred) ? coordination.deferred : [];
  const rows = ordered.map((id) => {
    const rank = ranking.findIndex((row) => row?.strategy_id === id);
    const d = deferred.find((item) => item?.strategy_id === id);
    const standing = coordination.preferred === id ? (research ? "preferred in the research comparison (not actionable)" : "preferred (Phase 4 still decides)") : d ? `deferred · ${d.reason ?? "no reason given"}` : "—";
    return `<tr data-coordination-candidate="${esc(id)}"><td>${rank >= 0 ? rank + 1 : "not ranked"}</td><td><span class="strategy-tag strategy-tag-${esc(id)}">${esc(tag(id))}</span> ${esc(STRATEGY_LABEL[id] ?? id)}</td><td>${esc(directionOf(id))}</td><td>${esc(estimateText(coordination.estimates?.[id]))}</td><td>${esc(standing)}</td></tr>`;
  }).join("");
  const table = rows
    ? `<div class="table-scroll"><table class="data-table coordination-table" id="coordination-candidates"><thead><tr><th>${research ? "Research rank" : "Rank"}</th><th>Candidate</th><th>Direction</th><th>Estimated reward:risk</th><th>Standing</th></tr></thead><tbody>${rows}</tbody></table></div>`
    : `<p class="analysis-muted" id="coordination-candidates" data-empty>No qualified candidate on this candle.</p>`;
  const overlaps = (coordination.overlaps ?? []).map((o) => `<li data-coordination-overlap>${esc(humanize(o?.direction))}: ${esc(names(o?.strategies))}${o?.note ? ` · ${esc(o.note)}` : ""}</li>`).join("");
  const duplicates = (coordination.duplicates ?? []).map((d) => `<li data-coordination-duplicate>${esc(names(d?.strategies))}${d?.note ? ` · ${esc(d.note)}` : ""}</li>`).join("");
  const criteria = (coordination.ranking_criteria ?? []).map((c) => `<li>${esc(c)}</li>`).join("");
  return `<div class="coordination-detail" id="coordination-detail">
    ${integrityLine}
    <p data-coordination-directions>Agreement: <strong>${esc(humanize(coordination.agreement))}</strong> · Bullish: ${esc(names(directions.bullish) || "none")} · Bearish: ${esc(names(directions.bearish) || "none")}</p>
    ${table}
    ${overlaps ? `<h5>Overlapping candidates (all recorded)</h5><ul>${overlaps}</ul>` : ""}
    ${duplicates ? `<h5>Duplicate opportunities (records kept)</h5><ul>${duplicates}</ul>` : ""}
    ${criteria ? `<details class="strategy-checks"><summary>Ranking criteria</summary><ol>${criteria}</ol></details>` : ""}
  </div>`;
}

export function strategiesMarkup(envelope, { drawer = false } = {}) {
  const problem = strategiesProblem(envelope);
  if (problem) return `<section class="analysis-section strategies-section" id="strategies-section"><h3>Four strategies</h3><p class="analysis-muted">${esc(problem)}.</p></section>`;
  const { suite, coordination } = envelope.strategies;
  const final = coordination?.final ?? {};
  const timeframe = envelope.result?.timeframe ?? envelope.timeframe;
  const eligibility = timeframeEligibility(timeframe);
  const research = eligibility !== "decision";
  const cards = STRATEGY_IDS.map((id) => strategyCardMarkup(id, suite.results[id], coordination, { drawer, eligibility, timeframe })).join("");
  return `<section class="analysis-section strategies-section" id="strategies-section" data-eligibility-section="${esc(eligibility)}"><h3>Four strategies</h3>
    ${eligibilityBanner(timeframe)}
    <p class="analysis-muted">Each strategy is evaluated independently on the same validated market. The coordinated assessment below does not replace the individual results. Strategies 2–4 use provisional, unvalidated parameters (${esc(suite.parameter_set ?? "")}).</p>
    <div class="strategy-grid">${cards}</div>
    <div class="strategy-coordination" data-coordination-state="${esc(final.state ?? "")}" data-coordination-mode="${research ? "research" : "decision"}"><h4>Coordinated assessment${research ? ` · research comparison, not an actionable ranking ${eligibilityChip(eligibility, timeframe)}` : ""}</h4>
      ${research ? `<p class="analysis-muted" data-research-comparison>The coordinator's result on ${esc(timeframe)} is shown for research. It is not an actionable opportunity ranking and cannot produce, rank or veto an actionable decision.</p>` : ""}
      <p><span class="badge ${research && FINAL_CLASS[final.state] === "good" ? "" : FINAL_CLASS[final.state] ?? ""}" data-final-state="${esc(final.state ?? "")}"${research && final.state === "CANDIDATE_FOR_PHASE4_REVIEW" ? " data-research-wording" : ""}>${esc(coordinatorStateLabel(final.state, research))}</span> ${coordination?.preferred ? `Preferred: ${esc(STRATEGY_LABEL[coordination.preferred])}` : "No preferred candidate"}</p>
      <ul>${(final.reasons ?? []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      ${coordinationDetailMarkup(coordination, { research })}
      <p class="analysis-muted">${esc(coordination?.restrictions?.costs ?? "")}. Not a trade instruction; Phase 4 is the sole risk authority.</p>
    </div></section>`;
}

// ---------------------------------------------------------------- evidence drawer (redesign)
// A side drawer with one strategy's complete evidence from the analysis already held in state;
// nothing is requested or recalculated. Escape or the close button dismisses it.
export function openStrategyDrawer(id) {
  state.drawer = { kind: "strategy", id };
  renderDrawer();
  document.querySelector("#drawer-close")?.focus();
}

export function closeDrawer() {
  const id = state.drawer?.id;
  state.drawer = null;
  renderDrawer();
  if (id) document.querySelector(`[data-strategy-drawer="${id}"]`)?.focus();
}

export function renderDrawer() {
  const root = document.querySelector("#drawer-root");
  if (!root) return;
  if (!state.drawer) { root.innerHTML = ""; return; }
  const id = state.drawer.id;
  const result = state.analysis?.strategies?.suite?.results?.[id];
  const checks = (result?.evidence ?? []).map((e) => `<li><span class="badge ${RESULT_CLASS[e.result] ?? ""}">${esc((e.result ?? "?").toUpperCase())}</span> ${esc(e.id ?? "")}${e.detail ? ` — ${esc(e.detail)}` : ""}</li>`).join("");
  root.innerHTML = `<div class="drawer-scrim" data-drawer-close></div>
    <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" id="strategy-drawer" data-drawer-strategy="${esc(id)}">
      <div class="drawer-head"><h2 id="drawer-title">${esc(STRATEGY_LABEL[id] ?? id)}</h2>${(() => { const tf = state.analysis?.result?.timeframe ?? state.analysis?.timeframe; const kind = timeframeEligibility(tf); return kind === "decision" ? "" : eligibilityChip(kind, tf); })()}<button class="button" type="button" id="drawer-close" data-drawer-close>Close</button></div>
      ${result ? `<dl class="strategy-facts"><dt>Status</dt><dd>${esc(humanize(result.setup_status))}</dd><dt>Direction</dt><dd>${esc(result.direction ? humanize(result.direction) : "none")}</dd>
        <dt>Version</dt><dd>${esc(result.strategy_ref ?? "—")}</dd><dt>Parameters</dt><dd>${esc(result.parameter_status ?? "—")}</dd>
        <dt>Reason codes</dt><dd>${esc((result.reason_codes ?? []).join(", ") || "none")}</dd></dl>
        <p>${esc(result.summary ?? "")}</p><h3>Conditions (${(result.evidence ?? []).length})</h3><ul class="rule-list">${checks || "<li>No conditions reported.</li>"}</ul>
        ${(result.cautions ?? []).length ? `<h3>Cautions</h3><ul class="rule-list">${result.cautions.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
        ${(result.limitations ?? []).length ? `<h3>Limitations</h3><ul class="rule-list">${result.limitations.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}`
        : `<p>No evaluation of this strategy is held for the selected market.</p>`}
      <p class="freshness">Each strategy is evaluated independently; the coordinated assessment never replaces these results. Not a trade instruction.</p>
    </aside>`;
}
