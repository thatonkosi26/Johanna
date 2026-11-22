import { state } from "./state.js";
import { esc } from "./format.js";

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

// ---------------------------------------------------------------- panel
const STATUS_CLASS = { qualified: "good", not_qualified: "", not_applicable: "warn", not_evaluable: "bad" };
const STATUS_LABEL = { qualified: "QUALIFIED", not_qualified: "NOT QUALIFIED", not_applicable: "NOT APPLICABLE", not_evaluable: "NOT EVALUABLE" };
const RESULT_CLASS = { pass: "good", fail: "bad", unavailable: "warn", not_applicable: "" };
const FINAL_LABEL = {
  NOT_EVALUABLE: "NOT EVALUABLE",
  NO_CANDIDATE: "NO CANDIDATE",
  CONFLICT_NO_PREFERENCE: "CONFLICT · NO PREFERENCE",
  CANDIDATES_TIED: "TIED · NO PREFERENCE",
  BELOW_ESTIMATED_MINIMUM: "BELOW ESTIMATED MINIMUM",
  CANDIDATE_FOR_PHASE4_REVIEW: "CANDIDATE FOR PHASE 4 REVIEW",
};

function relation(id, coordination) {
  if (!coordination || !(coordination.candidates ?? []).includes(id)) return null;
  if (coordination.preferred === id) return "preferred candidate (Phase 4 still decides)";
  const deferred = (coordination.deferred ?? []).find((d) => d.strategy_id === id);
  const agreement = coordination.agreement === "conflicting" ? "conflicts with an opposing candidate" : coordination.agreement === "agreeing" ? "agrees with another candidate" : "single candidate";
  return deferred ? `${agreement}; deferred: ${deferred.reason}` : agreement;
}

function levelText(level) {
  if (!level) return "—";
  return `${analysisValue(level.low)}–${analysisValue(level.high)} · strength ${level.strength ?? "?"}`;
}

export function strategyCardMarkup(id, result, coordination) {
  const status = result?.setup_status ?? "not_evaluable";
  const checks = (result?.evidence ?? []).map((e) => `<li class="strategy-check"><span class="badge ${RESULT_CLASS[e.result] ?? ""}">${esc((e.result ?? "?").toUpperCase())}</span> ${esc(e.id ?? "")}${e.direction ? ` (${esc(e.direction)})` : ""}${e.detail ? ` · ${esc(e.detail)}` : ""}</li>`).join("");
  const rel = relation(id, coordination);
  return `<article class="strategy-card" data-strategy-card="${esc(id)}">
    <header><span class="strategy-tag" style="color:var(${STRATEGY_COLOR[id]})">${esc(STRATEGY_TAG[id])}</span> <strong>${esc(STRATEGY_LABEL[id])}</strong> <span class="badge ${STATUS_CLASS[status] ?? ""}" data-strategy-status="${esc(status)}">${esc(STATUS_LABEL[status] ?? status)}</span></header>
    <p class="strategy-summary">${esc(result?.summary ?? "No result.")}</p>
    <dl class="strategy-facts">
      <dt>Applicable</dt><dd>${esc(result?.applicability?.applicable == null ? "unknown" : result.applicability.applicable ? "yes" : "no")}${result?.applicability?.reason ? ` · ${esc(result.applicability.reason)}` : ""}</dd>
      <dt>Direction</dt><dd>${esc(result?.direction ? humanize(result.direction) : "none")}</dd>
      <dt>Structure reference</dt><dd>${esc(result?.structure_reference ? `${result.structure_reference.kind} ${analysisValue(result.structure_reference.price)}` : "—")}</dd>
      <dt>Selected level</dt><dd>${esc(levelText(result?.selected_level))}</dd>
      <dt>Reasons</dt><dd>${esc((result?.reason_codes ?? []).join(", ") || "—")}</dd>
      <dt>Relation</dt><dd>${esc(rel ?? "not a candidate")}</dd>
      <dt>Parameters</dt><dd>${esc(result?.parameter_status ?? "—")}</dd>
    </dl>
    ${(result?.cautions ?? []).length ? `<p class="strategy-cautions">Cautions: ${esc(result.cautions.join("; "))}</p>` : ""}
    <details class="strategy-checks"><summary>Conditions (${(result?.evidence ?? []).length})</summary><ul>${checks}</ul></details>
  </article>`;
}

export function strategiesMarkup(envelope) {
  const problem = strategiesProblem(envelope);
  if (problem) return `<section class="analysis-section strategies-section" id="strategies-section"><h3>Four strategies</h3><p class="analysis-muted">${esc(problem)}.</p></section>`;
  const { suite, coordination } = envelope.strategies;
  const final = coordination?.final ?? {};
  const cards = STRATEGY_IDS.map((id) => strategyCardMarkup(id, suite.results[id], coordination)).join("");
  return `<section class="analysis-section strategies-section" id="strategies-section"><h3>Four strategies</h3>
    <p class="analysis-muted">Each strategy is evaluated independently on the same validated market. The coordinated assessment below does not replace the individual results. Strategies 2–4 use provisional, unvalidated parameters (${esc(suite.parameter_set ?? "")}).</p>
    <div class="strategy-grid">${cards}</div>
    <div class="strategy-coordination" data-coordination-state="${esc(final.state ?? "")}"><h4>Coordinated assessment</h4>
      <p><span class="badge ${final.state === "CANDIDATE_FOR_PHASE4_REVIEW" ? "good" : final.state === "CONFLICT_NO_PREFERENCE" ? "bad" : ""}">${esc(FINAL_LABEL[final.state] ?? final.state ?? "—")}</span> ${coordination?.preferred ? `Preferred: ${esc(STRATEGY_LABEL[coordination.preferred])}` : "No preferred candidate"}</p>
      <ul>${(final.reasons ?? []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      <p class="analysis-muted">${esc(coordination?.restrictions?.costs ?? "")}. Not a trade instruction; Phase 4 is the sole risk authority.</p>
    </div></section>`;
}
