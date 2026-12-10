import { POLL, state } from "../shared/state.js";
import { emptyState, esc, reasonText, stampSeconds } from "../shared/format.js";
import { fetchJson } from "../shared/api.js";

// ---------------------------------------------------------------- Phase 7: cost & risk intelligence
// Presentation only. Every figure, status, category and limit comes from the backend Risk Engine
// (/api/risk/proposal) or the cost-readiness diagnostic (/api/costs/readiness); nothing is
// recalculated here. "Passed" for one check is never shown as an approval: only the RE status is.

// Human labels for the RE's categories (risk_engine.CATEGORIES).
export const CATEGORY_LABEL = {
  INPUT_UNAVAILABLE: "Input unavailable",
  AUTHORISATION: "Strategy authorisation",
  CONSTRUCTION: "Trade construction",
  BROKER_SPECIFICATION: "Broker specification",
  CALCULATION_INCOMPLETE: "Calculation incomplete",
  COST_EVIDENCE: "Cost evidence missing",
  COST_LIMIT: "Cost limit",
  BLOCKED_BY_COSTS: "Blocked by costs",
  RISK_LIMIT: "Risk limit",
  MARGIN: "Margin",
  EXPOSURE: "Currency exposure",
  CORRELATION: "Correlation",
  ALLOCATION: "Simultaneous allocation",
};
const num = (value, digits = 2) => (typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—");
const rows = (list) => `<div class="info-list">${list.map(([label, value, key]) => `<div class="info-row"${key ? ` data-risk-field="${esc(key)}"` : ""}><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div>`;

export function categoryChip(category) {
  if (!category) return "";
  return `<span class="field-chip category-chip" data-category="${esc(category)}">${esc(CATEGORY_LABEL[category] ?? category.replaceAll("_", " ").toLowerCase())}</span>`;
}

// One rejection / unverified item with its category; a check blocked by missing costs is labelled
// as dependent (it could not be evaluated), distinct from an independent failure.
export function reasonItem(item) {
  const blocked = item.blocked_by === "costs";
  return `<li data-reason-category="${esc(item.category ?? "")}"${blocked ? " data-blocked-by-costs" : ""}><strong>${esc(String(item.area ?? "").replaceAll("_", " "))}</strong> ${categoryChip(item.category)} ${esc(item.reason)}${blocked ? ' <em class="blocked-note">(dependent check: not evaluable until costs are established)</em>' : ""}</li>`;
}

// Summary line of the categories behind the status, so a cost-only UNVERIFIED cannot be mistaken
// for a verified rule breach (or the reverse).
export function categorySummary(data) {
  const cats = data.categories ?? {};
  const rej = cats.rejection_reasons ?? [];
  const unv = cats.unverified ?? [];
  if (!rej.length && !unv.length) return "";
  const part = (label, list) => (list.length ? `<span class="category-group"><span class="category-group-label">${esc(label)}</span> ${list.map(categoryChip).join(" ")}</span>` : "");
  return `<div class="panel-note category-summary" id="risk-categories">${part("Rejected by", rej)}${part("Unverified because of", unv)}</div>`;
}

export function blockedMarkup(data) {
  const blocked = data.blocked_checks ?? [];
  if (!blocked.length) return "";
  return `<section class="panel" id="risk-blocked"><div class="panel-head"><span class="panel-title">Checks blocked by missing costs</span><span class="panel-meta">DEPENDENT · NOT EVALUATED</span></div>
    <div class="panel-note">These checks need the cost-inclusive loss. Every check that does not depend on costs (broker, construction, exposure, the MT5 calculator and margin at the volume bounds) was evaluated independently and is shown under Validations.</div>
    <ul class="risk-list blocked-list">${blocked.map((b) => `<li data-blocked="${esc(`${b.area}.${b.id}`)}"><strong>${esc(String(b.area).replaceAll("_", " "))} · ${esc(String(b.id).replaceAll("_", " "))}</strong> ${esc(b.reason)}</li>`).join("")}</ul></section>`;
}

// Margin: a verified volume has one evaluation; without established costs the backend evaluates
// the broker minimum and the price-risk-only maximum volume (bounds mode).
export function marginRows(margin, cur) {
  if (margin?.mode === "bounds") {
    const lo = margin.at_minimum_volume ?? {};
    const hi = margin.at_maximum_volume;
    return [
      ["Mode", "Volume bounds (costs not established)", "margin_mode"],
      ["At minimum volume", lo.volume != null ? `${lo.volume} lots · MT5 ${num(lo.mt5_calculator, 4)} ${cur} · free margin after ${num(lo.free_margin_after)} ${cur}` : "—", "margin_min"],
      ["At maximum possible volume", hi ? `${hi.volume} lots · MT5 ${num(hi.mt5_calculator, 4)} ${cur} · free margin after ${num(hi.free_margin_after)} ${cur}` : "Not evaluated (the minimum-volume check did not pass)", "margin_max"],
      ["Basis", margin.basis ?? "—"],
    ];
  }
  const m = margin ?? {};
  return [
    ["MT5 margin calculator", m.mt5_calculator != null ? `${num(m.mt5_calculator, 4)} ${cur}` : "—"],
    ["Formula (contract × volume × rate / leverage)", m.formula != null ? `${num(m.formula, 4)} ${cur}` : "—"],
    ["Margin requirement (used)", m.estimated != null ? `${num(m.estimated, 4)} ${cur}` : "—", "margin_required"],
    ["Free margin before / after", `${num(m.free_margin_before)} / ${num(m.free_margin_after)} ${cur}`, "free_margin_after"],
    ["Margin level after", m.margin_level_after_percent != null ? `${num(m.margin_level_after_percent, 0)} %${m.margin_call_percent != null ? ` (margin call ${m.margin_call_percent} %)` : ""}` : "—"],
  ];
}

const membershipLabel = { correlated: "correlated", not_correlated: "not correlated", unknown: "UNKNOWN (no usable estimate)" };

export function exposureMarkup(data) {
  const e = data.exposure;
  const v = data.validations?.exposure;
  if (!e) {
    const why = v?.checks?.[0]?.detail ?? "not evaluated: an earlier stage stopped the assessment";
    return `<section class="panel" id="risk-exposure"><div class="panel-head"><span class="panel-title">Exposure &amp; correlation</span><span class="panel-meta">${esc(String(v?.status ?? "not evaluated").replaceAll("_", " ").toUpperCase())}</span></div>${emptyState("Exposure not evaluated", why)}</section>`;
  }
  const cur = data.sizing?.currency ?? "USC";
  const limits = e.limits ?? {};
  const group = e.correlated_group ?? {};
  const list = [
    ["Open positions + pending + this proposal", e.open_count_with_proposal != null ? `${e.open_count_with_proposal} of max ${limits.max_open_positions}` : "Unverified", "exposure_count"],
    ...((e.currency ?? []).map((c) => [`${c.direction} ${c.currency} risk`, `${num(c.existing_risk)} existing · limit ${num(c.limit)} ${cur} (${limits.max_currency_risk_pct}%) · headroom ${num(c.headroom)}`, `exposure_currency_${c.currency}`])),
    ["Correlated group (known)", `${num(group.known_risk)} ${cur} · limit ${num(group.limit)} (${limits.max_correlated_risk_pct}%) · headroom ${num(group.headroom)}`, "exposure_group"],
    ["Correlation not established", group.unknown_risk ? `${num(group.unknown_risk)} ${cur} of open risk has no usable estimate: the limit cannot be verified` : "none", "exposure_unknown"],
    ["Proposed risk", e.proposed_risk != null ? `${num(e.proposed_risk)} ${cur}` : "Not established (costs unverified)", "exposure_proposed"],
    ["Method", group.method ?? "—"],
  ];
  const members = (group.members ?? []).length
    ? `<table class="data-table compact" id="risk-exposure-members"><thead><tr><th>Open item</th><th>Side</th><th>Risk</th><th>Correlation</th><th>Group</th></tr></thead><tbody>${group.members.map((m) => `<tr data-member="${esc(m.symbol)}" data-membership="${esc(m.membership)}"><td>${esc(m.symbol)} · ${esc(m.kind)}</td><td>${esc(m.side ?? "—")}</td><td>${num(m.risk)}</td><td>${esc(m.evidence ?? "—")}</td><td>${esc(membershipLabel[m.membership] ?? m.membership)}</td></tr>`).join("")}</tbody></table>`
    : `<div class="panel-note">No open positions or pending orders.</div>`;
  return `<section class="panel" id="risk-exposure"><div class="panel-head"><span class="panel-title">Exposure &amp; correlation</span><span class="panel-meta">${esc(String(v?.status ?? "—").replaceAll("_", " ").toUpperCase())}</span></div>${rows(list)}${members}</section>`;
}

function evidenceText(component) {
  const ev = component?.evidence;
  if (!ev) return "—";
  const rec = ev.record;
  if (!rec) return `${ev.status}${ev.reason ? ` · ${ev.reason}` : ""}`;
  return `${ev.status} · ${rec.source_reference} · evidence ${stampSeconds(rec.evidence_date)} · approved ${stampSeconds(rec.approved_at_utc)} · expires ${stampSeconds(rec.expires_utc)}${ev.reason ? ` · ${ev.reason}` : ""}`;
}

// D16: where the Risk Engine's cost terms came from (backend view, shown verbatim).
const CLASS_TEXT = {
  production: "production evidence (user-approved registry records)",
  synthetic: "SYNTHETIC TEST EVIDENCE — not broker evidence",
  unclassified: "unclassified",
  none: "none (no approved cost terms)",
};

export function costSourceText(source) {
  if (!source) return "not reported";
  const klass = CLASS_TEXT[source.evidence_class] ?? String(source.evidence_class ?? "—");
  const status = String(source.status ?? "—").replaceAll("_", " ");
  return `${source.source ?? "—"} · ${status} · ${klass}${source.reason ? ` · ${source.reason}` : ""}`;
}

function gateComponentText(c) {
  const value = c.component === "commission" ? `${c.value} ${c.currency ?? ""}/lot (${c.basis}, per ${c.lot_units ?? "?"} units)` : `${c.value} ${c.unit} (${c.basis})`;
  return `${c.component} ${(c.instruments ?? []).join(", ")}: ${value} · ${c.evidence_class === "synthetic" ? "SYNTHETIC" : "production"} · ${c.source_reference} · approved ${stampSeconds(c.approved_at_utc)} · expires ${stampSeconds(c.expires_utc)}`;
}

export function costGateMarkup(gate) {
  if (!gate) return "";
  const comps = (gate.components ?? []).map((c) => `<li data-gate-component="${esc(c.component)}">${esc(gateComponentText(c))}</li>`).join("");
  const holding = (gate.holding ?? []).map((h) => `<li data-gate-holding="${esc(h.timeframe)}">holding ${esc(h.timeframe)}: ${esc(h.max_hours)} h · approved ${esc(stampSeconds(h.approved_at_utc))}</li>`).join("");
  const excluded = (gate.excluded ?? []).map((e) => `<li data-gate-excluded="${esc(e.code)}">${esc(e.component)} ${esc(e.timeframe ?? (e.instruments ?? []).join(", "))}: ${esc(e.code)} · ${esc(e.reason)}</li>`).join("");
  const body = comps || holding ? `<ul class="risk-list">${comps}${holding}</ul>` : `<div class="panel-note">No user-approved cost records: every proposal stays UNVERIFIED.</div>`;
  return `<div class="cost-gate" data-gate-class="${esc(gate.evidence_class ?? "none")}" data-gate-status="${esc(gate.status ?? "—")}"><div class="panel-note">Production cost gate: ${esc(costSourceText(gate))}</div>${body}${excluded ? `<div class="panel-note">Excluded from the gate:</div><ul class="risk-list">${excluded}</ul>` : ""}</div>`;
}

export function costIntelligenceMarkup(data) {
  const ci = data.cost_impact;
  if (!ci) return "";
  const cur = data.sizing?.currency ?? "USC";
  const comp = ci.components ?? {};
  const compText = (name) => {
    const c = comp[name] ?? {};
    const value = c.per_lot != null ? `${num(c.per_lot, 4)} ${cur}/lot` : "not established";
    return `${c.status ?? "—"} · ${value}${c.reason_code ? ` · ${c.reason_code}` : ""}${c.cause ? ` (cause: ${String(c.cause).replaceAll("_", " ")})` : ""}`;
  };
  const list = [
    ["Gross reward : risk", `1 : ${num(ci.gross_reward_risk)} (spread included)`, "ci_gross"],
    ci.established
      ? ["Net reward : risk", `1 : ${num(ci.net_reward_risk)} · all costs established`, "ci_net"]
      : ["Net reward : risk", `Not established · at most 1 : ${num(ci.net_reward_risk_upper_bound)} on the established costs alone`, "ci_net"],
    ["Cost per lot", ci.established ? `${num(ci.cost_per_lot, 4)} ${cur}` : `at least ${num(ci.cost_per_lot_lower_bound, 4)} ${cur} (lower bound: missing costs are never zero)`, "ci_cost"],
    ["Cost share of risk", `${num(ci.cost_share_of_risk_pct, 2)} %${ci.share_is_lower_bound ? " (lower bound)" : ""}`, "ci_share"],
    ["Reward reduction", `${num(ci.reward_reduction_pct, 2)} %${ci.share_is_lower_bound ? " (lower bound)" : ""}`, "ci_reduction"],
    ["Spread", `${comp.spread?.per_lot != null ? `${num(comp.spread.per_lot, 4)} ${cur}/lot` : "—"} · included in the entry and exit prices (not added again)`, "ci_spread"],
    ["Commission", compText("commission"), "ci_commission"],
    ["Commission evidence", evidenceText(data.costs?.commission), "ci_commission_evidence"],
    ["Swap", compText("swap"), "ci_swap"],
    ["Swap holding assumption", data.costs?.swap?.holding ? `${data.costs.swap.holding.usable ? "approved" : "not approved"}${data.costs.swap.holding.reason ? ` · ${data.costs.swap.holding.reason}` : ""}` : "—", "ci_holding"],
    ["Slippage", compText("slippage"), "ci_slippage"],
    ["Slippage evidence", evidenceText(data.costs?.slippage), "ci_slippage_evidence"],
    ["Reason codes", (ci.reason_codes ?? []).join(", ") || "none", "ci_codes"],
    ["Cost evidence source", costSourceText(data.costs?.terms?.source), "ci_source"],
  ];
  return `<section class="panel" id="risk-cost-intelligence"><div class="panel-head"><span class="panel-title">Cost intelligence</span><span class="panel-meta">${ci.established ? "ALL COSTS ESTABLISHED" : "COSTS NOT ESTABLISHED"}</span></div>${rows(list)}<div class="panel-note">Synthetic or missing evidence is never shown as broker evidence. Cost terms version ${esc(data.costs?.terms?.version ?? "—")}; configured: ${data.costs?.terms?.configured ? "yes" : "no"}.</div></section>`;
}

// ---------------------------------------------------------------- cost readiness (diagnostic)
export const READINESS_MAX_AGE_MS = 300000;

export async function refreshCostReadiness(poller) {
  const r = state.costReadiness;
  if (r.busy || (r.receivedAt && Date.now() - r.receivedAt < READINESS_MAX_AGE_MS && !r.error)) return;
  r.busy = true;
  const seq = ++r.seq;
  try {
    const result = await fetchJson("/api/costs/readiness", poller, POLL.riskTimeoutMs);
    if (result.aborted || seq !== r.seq) return;
    const payload = result.payload;
    if (result.error || !Array.isArray(payload?.instruments)) {
      r.error = result.error ?? { message: "Malformed cost-readiness answer" };
    } else {
      r.payload = payload;
      r.receivedAt = Date.now();
      r.error = null;
    }
  } finally {
    r.busy = false;
  }
}

export function costReadinessMarkup() {
  const { payload, error, receivedAt } = state.costReadiness;
  const head = `<div class="panel-head"><span class="panel-title">Cost evidence readiness</span><span class="panel-meta">DIAGNOSTIC ONLY · APPROVES NOTHING</span></div>`;
  if (!payload) {
    const body = error ? emptyState("Readiness unavailable", error.message || reasonText(error.reason), "error-state") : emptyState("Loading", "Waiting for the cost-readiness diagnostic.");
    return `<section class="panel" id="cost-readiness">${head}${body}</section>`;
  }
  const stale = error || Date.now() - receivedAt > READINESS_MAX_AGE_MS;
  const items = payload.instruments.map((i) => `<tr data-readiness="${esc(i.broker_symbol)}"><td>${esc(i.broker_symbol)}</td><td>${esc(i.commission?.status ?? "—")}</td><td>${esc(i.slippage?.status ?? "—")}</td><td>${esc(Object.entries(i.holding ?? {}).map(([tf, h]) => `${tf} ${h.usable ? "approved" : "missing"}`).join(" · "))}</td><td data-approval-possible="${i.approval_possible ? "yes" : "no"}">${i.approval_possible ? "evidence complete (not an approval)" : esc((i.blocking_reasons ?? []).join("; "))}</td></tr>`).join("");
  return `<section class="panel" id="cost-readiness">${head}${stale ? `<div class="risk-stale">Not current${error ? `: ${esc(error.message || reasonText(error.reason))}` : ""}.</div>` : ""}<div class="panel-note">${esc(payload.label)} · configuration: ${esc(String(payload.account_type ?? "—").replaceAll("_", " "))} (USC; 1 USD = 100 USC) · production cost terms configured: ${payload.production_terms_configured ? "yes" : "no"} · evaluated ${esc(stampSeconds(payload.evaluated_at_utc))}</div>${costGateMarkup(payload.cost_gate)}<div class="panel-note">Collected broker evidence is research only until you record it and approve it in the cost-policy registry; nothing is promoted automatically.</div><table class="data-table compact"><thead><tr><th>Instrument</th><th>Commission</th><th>Slippage</th><th>Holding (M15 decision · H1/H4/D1 research)</th><th>Blocking</th></tr></thead><tbody>${items}</tbody></table></section>`;
}
