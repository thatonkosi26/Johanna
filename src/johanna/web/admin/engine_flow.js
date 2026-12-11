// Admin -> How the engine works (2026-12-09): three interactive flow diagrams of the engine AS
// IMPLEMENTED (traced from intelligence/decision_cycle.py, backend/control.py and the risk and
// execution modules), not an idealised design. Where the target architecture differs (RD-7 /
// RD-10), the difference is stated on the node.
//
// Honesty rule: there is no per-stage telemetry in this version, so the diagrams are labelled an
// ARCHITECTURAL EXPLANATION. A node shows a state only when the backend reports it as a fact
// (execution disabled by policy, a capability not built, an AI switch state, the last cycle's
// recorded outcome). Nothing here invents a stage status, duration, model result or execution.
import { state } from "../shared/state.js";
import { esc, pageHeading, setInner } from "../shared/format.js";
import { wsGet } from "../shared/workspace.js";
import { marketStatus } from "../shared/status.js";

const flow = { scan: undefined, ai: undefined, selected: null, detailed: false, seq: 0 };

// Node: id, title, simple (shown in simple mode), responsibility, input, output, blockedBy, page,
// authority (optional badge), status(): [state, label] from backend facts, or null.
const DIAGRAMS = [
  {
    id: "a",
    title: "A. Opportunity identification",
    blurb: "From market data to strategy-generated opportunities, for one instrument at a time.",
    nodes: [
      { id: "universe", title: "Instrument universe", simple: true, responsibility: "Choose the instruments for this cycle from the account profile or watchlist.", input: "Account profile instruments, watchlist", output: "Up to 4 supported instruments (EURUSD, GBPUSD, USDJPY)", blockedBy: "No supported instrument configured. Unsupported, duplicate or over-limit instruments are excluded and reported with a reason (RD-11).", page: "market-ops", status: () => (flow.scan && !flow.scan.error ? ["done", `${(flow.scan.members ?? []).length} in last cycle`] : null) },
      { id: "data", title: "M15 market data", simple: true, responsibility: "Read closed M15 candles and live quotes from MT5 (read-only).", input: "MT5 terminal", output: "Candle window per instrument", blockedBy: "MT5 not running or not connected; market closed.", page: "market-ops", status: () => (marketStatus() === "LIVE" ? ["done", "Market data live"] : marketStatus() === "LOADING" ? null : ["blocked", "Market data not live"]) },
      { id: "quality", title: "Data quality and freshness", simple: false, responsibility: "Validate the candle window (T4) and data recency; refuse rather than guess.", input: "Candle window", output: "Validated window or a rejection with its reason", blockedBy: "Missing, stale or gapped candles; candles inside a configured market closure.", page: "market-ops" },
      { id: "analysis", title: "Market analysis", simple: true, responsibility: "Market state, structure and volatility for the instrument (T0–T6).", input: "Validated window, H1/H4/D1 context", output: "Analysis envelope", blockedBy: "A failed validation makes the analysis unavailable (rule R1).", page: "market-ops" },
      { id: "strategies", title: "Four strategies", simple: true, responsibility: "TC2 trend continuation, BR1 breakout-retest, RR3 range reversal and LS1 liquidity sweep evaluate the same envelope.", input: "Analysis envelope", output: "Strategy suite: candidates or no setup, with evidence", blockedBy: "No usable strategy suite (the instrument becomes incomplete).", page: "strategies" },
      { id: "coordinate", title: "Strategy coordination", simple: false, responsibility: "The per-instrument coordinator (v2) reconciles the four strategies into one state and a preferred strategy. Recomputed, never trusted as supplied.", input: "Strategy suite", output: "Coordinated state per instrument", blockedBy: "Conflicting strategies or missing evidence resolve to no trade.", page: "strategies" },
      { id: "candidate", title: "Opportunity", simple: true, responsibility: "An instrument whose coordinated state authorises a risk assessment becomes an opportunity.", input: "Coordinated state", output: "Opportunity (not a trade)", blockedBy: "Coordination did not reach the authorising state.", page: "risk" },
    ],
  },
  {
    id: "b",
    title: "B. Decision processing",
    blurb: "From an opportunity to a decision and, separately, to execution. The Risk Engine is the final risk authority.",
    nodes: [
      { id: "re", title: "Risk Engine assessment", simple: true, authority: "Final risk authority", responsibility: "Deterministic sizing, limits and cost checks (Risk Engine v9) for the instrument's preferred strategy.", input: "Opportunity, account data, transaction costs", output: "APPROVED / REJECTED / UNVERIFIED with volume", blockedBy: "Unknown costs (no volume), limits exceeded, unverifiable account data.", page: "risk" },
      { id: "ml", title: "ML candidate quality", simple: false, responsibility: "Planned: a shadow-only quality score for strategy candidates. It may never raise permission or approve.", input: "—", output: "—", blockedBy: "Not built: Phase 6 is deferred until Phase 7 acceptance, M15 history and replay.", page: "research-tools", status: () => ["off", "Not built"] },
      { id: "gemini", title: "Gemini Trading Intelligence", simple: false, authority: "Advisory only", responsibility: "Optional contextual annotation of ranked opportunities, requested by an administrator. Shadow-only: it never changes eligibility, ranking, sizing or execution.", input: "Ranked opportunity, permitted context", output: "Validated annotation (recorded)", blockedBy: "Master or capability switch off, deployment gate off, no API key, usage limit.", page: "ai-settings", status: () => (flow.ai?.trading_intelligence?.state ? [flow.ai.trading_intelligence.state === "ENABLED" ? "done" : "off", flow.ai.trading_intelligence.state.toLowerCase()] : null) },
      { id: "portfolio", title: "Portfolio allocation", simple: true, responsibility: "Approved proposals are checked together against one exposure sample and pairwise correlation (Phase 7). It can only lower a result.", input: "Risk Engine results, exposure sample, correlation", output: "Adjusted (never raised) results", blockedBy: "Exposure unavailable: treated as unknown, never as zero.", page: "config-risk" },
      { id: "rank", title: "Cross-instrument ranking", simple: true, responsibility: "Build the opportunity set and rank opportunities across instruments (R-Phase 4); attach calendar risk.", input: "Adjusted results, calendar snapshot", output: "Ranked opportunity set", blockedBy: "—", page: "risk" },
      { id: "final", title: "Final decision", simple: true, responsibility: "Deterministic resolution (R-Phase 5): REVIEW_MANUAL, NO_TRADE or WAIT. Any incomplete instrument makes the whole cycle WAIT today (RD-10 will isolate it).", input: "Ranked set, calendar", output: "Final decision, recorded in the journal", blockedBy: "Incomplete instruments (CYCLE_INCOMPLETE), calendar conflicts.", page: "signals", status: () => (flow.scan && !flow.scan.error ? ["done", `Last: ${flow.scan.final_decision?.state ?? "—"}`] : null) },
      { id: "permission", title: "Execution permission", simple: false, responsibility: "The operating mode decides who may act: Manual (people only), Assisted (Johanna prepares plans for approval), Autonomous. The emergency stop overrides all.", input: "Final decision, operating mode", output: "Trade plan awaiting approval (Assisted/Autonomous)", blockedBy: "Manual mode, emergency stop.", page: "control" },
      { id: "gateway", title: "Execution gateway", simple: true, authority: "Approved ≠ executable", responsibility: "Re-runs the Risk Engine on the approved plan, then hands it to the execution service.", input: "Approved plan", output: "Order request", blockedBy: "A fresh Risk Engine result that no longer approves.", page: "control" },
      { id: "execution", title: "Order execution", simple: true, responsibility: "Sends orders to the broker.", input: "Order request", output: "—", blockedBy: "Disabled by design: there is no order_send; every submission is refused and recorded.", page: "control", status: () => ["blocked", "Disabled"] },
      { id: "lifecycle", title: "Position lifecycle", simple: false, responsibility: "Planned: manage open positions and pending orders.", input: "—", output: "—", blockedBy: "Not built (part of the execution engine workstream).", page: "positions", status: () => ["off", "Not built"] },
      { id: "monitor", title: "Monitoring and reconciliation", simple: false, responsibility: "Compare broker state with Johanna's records.", input: "Broker observations", output: "Discrepancies", blockedBy: "Built but not activated (separate approval).", page: "positions", status: () => ["off", "Not active"] },
    ],
  },
  {
    id: "c",
    title: "C. Multiple instruments in one cycle",
    blurb: "How a cycle with several instruments is processed today, and what stays portfolio-wide.",
    lanes: true,
    nodes: [
      { id: "lanes", title: "Per-instrument paths", simple: true, responsibility: "Each instrument gets its own analysis, validation, strategy suite, coordination and Risk Engine assessment. Today the paths run one after another (sequentially); concurrent analysis is designed but waits for RD-10 (see the roadmap).", input: "1–4 instruments", output: "One result per instrument: complete or incomplete with a reason", blockedBy: "A failure is recorded on that instrument only; it never alters another instrument's analysis.", page: "market-ops" },
      { id: "collect", title: "Collect results", simple: true, responsibility: "Results are gathered in request order, so ranking never depends on which instrument finished first.", input: "Per-instrument results", output: "Ordered rows", blockedBy: "—", page: "market-ops" },
      { id: "exposure", title: "Portfolio exposure and correlation", simple: true, responsibility: "One exposure sample and pairwise correlation for the whole cycle; checked jointly across instruments.", input: "Rows, account exposure", output: "Lower-only adjustments", blockedBy: "Portfolio-wide: unavailable exposure or account identity fails closed for every instrument.", page: "config-risk" },
      { id: "rankc", title: "Cross-instrument ranking", simple: true, responsibility: "Rank opportunities across instruments.", input: "Adjusted rows", output: "Ranked set", blockedBy: "—", page: "risk" },
      { id: "finalc", title: "Final decision", simple: true, responsibility: "Today: one cycle-level decision; an incomplete instrument makes the cycle WAIT (CYCLE_INCOMPLETE). After RD-10: per-opportunity decisions with instrument-level isolation and a conservative bound for failed instruments.", input: "Ranked set", output: "Cycle decision", blockedBy: "Incomplete instrument (today); portfolio or system failure (always fails closed).", page: "signals" },
    ],
  },
];

const STATE_LABEL = { done: "Reported", blocked: "Blocked", off: "Not active", failed: "Failed" };

export async function loadEngineFlow() {
  const seq = ++flow.seq;
  const [scan, ai] = await Promise.all([wsGet("/control/scan"), wsGet("/ai/status")]);
  if (seq !== flow.seq) return;
  flow.scan = scan.ok ? scan.payload?.scan ?? null : { error: true };
  flow.ai = ai.ok ? ai.payload : null;
  renderEngineFlow();
}

function nodeMarkup(diagram, node, index, count) {
  const status = node.status?.() ?? null;
  const selected = flow.selected === `${diagram.id}:${node.id}`;
  return `<li class="flow-step">
    <button class="flow-node ${status ? esc(status[0]) : "arch"}${selected ? " selected" : ""}" type="button" data-flow-node="${esc(diagram.id)}:${esc(node.id)}" aria-expanded="${selected}" aria-controls="flow-detail-${esc(diagram.id)}">
      <span class="flow-node-index" aria-hidden="true">${index + 1}</span>
      <span class="flow-node-title">${esc(node.title)}</span>
      ${node.authority ? `<span class="flow-authority">${esc(node.authority)}</span>` : ""}
      <span class="flow-node-state">${status ? `${esc(STATE_LABEL[status[0]] ?? "")}: ${esc(status[1])}` : "Architecture"}</span>
    </button>${index < count - 1 ? '<span class="flow-arrow" aria-hidden="true"></span>' : ""}</li>`;
}

function detailMarkup(diagram) {
  const [did, nid] = (flow.selected ?? "").split(":");
  const node = did === diagram.id ? diagram.nodes.find((n) => n.id === nid) : null;
  if (!node) return `<p class="muted small">Select a step to see what it does, what it needs and what can block it.</p>`;
  const status = node.status?.();
  return `<h4>${esc(node.title)}</h4>
    <dl class="flow-facts">
      <dt>Responsibility</dt><dd>${esc(node.responsibility)}</dd>
      <dt>Input</dt><dd>${esc(node.input)}</dd>
      <dt>Output</dt><dd>${esc(node.output)}</dd>
      <dt>Can be blocked by</dt><dd>${esc(node.blockedBy)}</dd>
      <dt>Status</dt><dd>${status ? `${esc(STATE_LABEL[status[0]] ?? "")}: ${esc(status[1])} (reported by the backend)` : "No live stage telemetry in this version: architectural description only."}</dd>
    </dl>
    <button class="text-link" type="button" data-page="${esc(node.page)}">Open the detailed page</button>`;
}

function diagramMarkup(diagram) {
  const nodes = flow.detailed ? diagram.nodes : diagram.nodes.filter((n) => n.simple);
  return `<section class="panel flow-diagram" id="flow-${esc(diagram.id)}" aria-labelledby="flow-${esc(diagram.id)}-title">
    <div class="panel-head"><h2 class="panel-title" id="flow-${esc(diagram.id)}-title">${esc(diagram.title)}</h2></div>
    <div class="home-card-body"><p class="muted small">${esc(diagram.blurb)}</p>
      ${diagram.lanes ? `<div class="flow-lanes" aria-hidden="true">${["EURUSD", "GBPUSD", "USDJPY"].map((s) => `<span>${s}: data → analysis → strategies → coordination → risk</span>`).join("")}</div>` : ""}
      <ol class="flow-track" aria-label="${esc(diagram.title)} steps, in order">${nodes.map((n, i) => nodeMarkup(diagram, n, i, nodes.length)).join("")}</ol>
      <div class="flow-detail" id="flow-detail-${esc(diagram.id)}" aria-live="polite">${detailMarkup(diagram)}</div>
    </div></section>`;
}

function lastCycle() {
  const scan = flow.scan;
  if (scan === undefined) return '<p class="muted small">Reading the last recorded cycle…</p>';
  if (!scan || scan.error) return '<p class="muted small">No cycle has run since the backend started, so no recorded outcome is shown.</p>';
  const excluded = (scan.excluded_instruments ?? []).map((e) => `${e.symbol} (${e.reason})`).join(", ");
  return `<p class="small">Last recorded cycle: <strong>${esc(new Date(scan.scanned_at).toLocaleString())}</strong> · instruments ${esc((scan.members ?? []).join(", ") || "none")}${excluded ? ` · excluded ${esc(excluded)}` : ""} · final decision <strong>${esc(scan.final_decision?.state ?? "—")}</strong> · execution ${esc(scan.execution ?? "DISABLED")}.</p>`;
}

function body() {
  return `<div class="flow-banner" role="note"><strong>Architectural explanation, not a live trace.</strong> Johanna does not record per-stage timings yet. A step shows a state only when the backend reports it as a fact; every other step is labelled "Architecture".</div>
    ${lastCycle()}
    <div class="flow-toolbar" role="group" aria-label="Detail level"><button class="button${flow.detailed ? "" : " primary"}" type="button" data-flow-mode="simple" aria-pressed="${!flow.detailed}">Simple</button><button class="button${flow.detailed ? " primary" : ""}" type="button" data-flow-mode="detailed" aria-pressed="${flow.detailed}">Detailed</button></div>
    ${DIAGRAMS.map(diagramMarkup).join("")}
    <p class="muted small">Authority: the Risk Engine is the final risk authority. Neither ML nor Gemini can approve a trade, override the Risk Engine, change trade levels or authorise execution. An approved decision is not an executable order: execution is disabled in this version.</p>`;
}

export function engineFlowPage() {
  return `${pageHeading("How the Engine Works", "Opportunity identification, decision processing and multi-instrument cycles, as implemented")}<div id="engine-flow-body">${body()}</div>`;
}

export function renderEngineFlow() {
  if (state.page === "engine-flow") setInner(document.querySelector("#engine-flow-body"), body());
}

document.addEventListener("click", (event) => {
  const node = event.target.closest("[data-flow-node]");
  if (node) {
    flow.selected = flow.selected === node.dataset.flowNode ? null : node.dataset.flowNode;
    renderEngineFlow();
    document.querySelector(`[data-flow-node="${CSS.escape(node.dataset.flowNode)}"]`)?.focus();
    return;
  }
  const mode = event.target.closest("[data-flow-mode]");
  if (mode) {
    flow.detailed = mode.dataset.flowMode === "detailed";
    renderEngineFlow();
  }
});
