// DQ-A cost-evidence workbench (2026-12-08). Records, reviews and decides cost evidence in
// THROW-AWAY temporary journals only (backend: johanna.cost_workbench, /api/costs/workbench).
// Nothing here reaches the production journal, the production cost gate, COST_TERMS or any risk
// proposal: production writes are disabled in the backend code, not by this page. The session
// token is held in this module's memory only (never in storage, the URL or the DOM) and is lost
// when the page reloads, which ends this page's access to the session.
import { esc, pretty } from "../shared/format.js";

const BASE = "/api/costs/workbench";
const wb = {
  status: null, // GET /api/costs/workbench
  sessionId: null,
  token: null, // memory only
  tokenHeader: "X-Johanna-Workbench-Token",
  review: null,
  busy: false,
  message: null,
  tone: "neutral",
  drafts: {}, // typed values per form, so a page re-render never discards them
};

const CLOSED = new Set(["REJECTED", "INVALIDATED", "SUPERSEDED"]);

function draft(form, name, fallback = "") {
  const value = wb.drafts[form]?.[name];
  return value === undefined ? fallback : value;
}
const field = (form, name, label, { type = "text", placeholder = "", hint = "" } = {}) =>
  `<label class="wb-field"><span>${esc(label)}</span><input type="${type}" name="${esc(name)}" data-wb-form="${esc(form)}" value="${esc(draft(form, name))}" placeholder="${esc(placeholder)}" autocomplete="off" spellcheck="false">${hint ? `<small>${esc(hint)}</small>` : ""}</label>`;
const select = (form, name, label, options, fallback = "") => {
  const current = draft(form, name, fallback);
  return `<label class="wb-field"><span>${esc(label)}</span><select name="${esc(name)}" data-wb-form="${esc(form)}">${options.map(([value, text]) => `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`;
};

// ------------------------------------------------------------------ requests
async function request(method, path, body) {
  const headers = { Accept: "application/json" };
  const init = { method, cache: "no-store", headers };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  if (method !== "GET" && wb.token) headers[wb.tokenHeader] = wb.token;
  try {
    const response = await fetch(path, init);
    let payload = null;
    try { payload = await response.json(); } catch { payload = null; }
    if (!response.ok) {
      return { error: { code: payload?.error || `http_${response.status}`, message: payload?.message || `Backend returned ${response.status}` } };
    }
    return { payload };
  } catch {
    return { error: { code: "backend_unreachable", message: "The Johanna backend did not answer." } };
  }
}

function say(text, tone = "neutral") { wb.message = text; wb.tone = tone; }
function refused(error) {
  say(`Refused (${error.code}): ${error.message}`, "error");
  // final review WB-2: a session the backend no longer knows (ended, or the backend restarted)
  // is dropped from the page so a new one can be started
  if (error.code === "unknown_session" && wb.sessionId) {
    forget();
    say(`The temporary session has ended (${error.message}). Start a new one to continue.`, "error");
  }
}

async function loadStatus() {
  const result = await request("GET", BASE);
  if (result.error) refused(result.error);
  else wb.status = result.payload;
}

async function loadReview() {
  if (!wb.sessionId) return;
  const result = await request("GET", `${BASE}/${wb.sessionId}`);
  if (result.error) refused(result.error);
  else wb.review = result.payload;
}

async function act(work) {
  if (wb.busy) return;
  wb.busy = true;
  paint();
  try { await work(); } finally {
    wb.busy = false;
    paint();
  }
}

function forget() {
  window.removeEventListener("pagehide", closeOnExit);
  wb.sessionId = null;
  wb.token = null;
  wb.review = null;
  wb.drafts = {};
}

// Leaving the page loses the in-memory token, so an open session is ended on the way out
// (same-origin keepalive request; the backend also deletes every session when it stops). The
// listener exists only while a session is open, so the page's own listener set is otherwise
// unchanged.
function closeOnExit() {
  if (!wb.sessionId || !wb.token) return;
  try {
    fetch(`${BASE}/${wb.sessionId}/close`, { method: "POST", keepalive: true, cache: "no-store", headers: { "Content-Type": "application/json", [wb.tokenHeader]: wb.token }, body: "{}" });
  } catch { /* best effort: the backend removes sessions when it stops */ }
}

// ------------------------------------------------------------------ form payloads
function values(form) {
  return Object.fromEntries(Object.entries(wb.drafts[form] || {}).map(([key, value]) => [key, typeof value === "string" ? value.trim() : value]));
}
const numberOrText = (text) => (text !== "" && Number.isFinite(Number(text)) ? Number(text) : text);
function optional(target, key, text, convert = (v) => v) { if (text !== undefined && text !== "") target[key] = convert(text); }

function termsBody() {
  const v = values("terms");
  const symbol = v.symbol || wb.status?.instruments?.[0] || "";
  return { terms: { [symbol]: { fingerprint: v.fingerprint ?? "", contract_size: numberOrText(v.contract_size ?? ""), digits: numberOrText(v.digits ?? "") } } };
}

function evidenceBody() {
  const v = values("evidence");
  const instruments = (wb.status?.instruments || []).filter((s) => wb.drafts.evidence?.[`use_${s}`] === true);
  const body = {
    component: v.component || "commission",
    value: numberOrText(v.value ?? ""),
    currency: v.currency ? v.currency : null,
    unit: v.unit || "amount_per_lot",
    basis: v.basis || "per_side",
    instruments,
    source_reference: v.source_reference ?? "",
    source_description: v.source_description ?? "",
    evidence_date: v.evidence_date ?? "",
    effective_utc: v.effective_utc ?? "",
  };
  optional(body, "lot_units", v.lot_units, numberOrText);
  const fingerprints = Object.fromEntries(instruments.filter((s) => v[`fp_${s}`]).map((s) => [s, v[`fp_${s}`]]));
  if (Object.keys(fingerprints).length) body.broker_terms = fingerprints;
  optional(body, "supersedes", v.supersedes);
  return body;
}

function holdingBody() {
  const v = values("holding");
  const body = {
    timeframe: v.timeframe || "H1",
    max_hours: numberOrText(v.max_hours ?? ""),
    rationale: v.rationale ?? "",
    policy_version: v.policy_version ?? "",
    effective_utc: v.effective_utc ?? "",
  };
  optional(body, "supersedes", v.supersedes);
  return body;
}

// ------------------------------------------------------------------ actions
const ACTIONS = {
  async start() {
    const result = await request("POST", BASE, { mode: "temporary" });
    if (result.error) return refused(result.error);
    wb.sessionId = result.payload.session_id;
    wb.token = result.payload.token;
    wb.tokenHeader = result.payload.token_header || wb.tokenHeader;
    window.addEventListener("pagehide", closeOnExit);
    wb.drafts = {};
    say(`Temporary session ${wb.sessionId} started. Its token is held only in this page's memory.`, "ok");
    await loadStatus();
    await loadReview();
  },
  async refresh() { await loadReview(); },
  async close() {
    const result = await request("POST", `${BASE}/${wb.sessionId}/close`, {});
    if (result.error) return refused(result.error);
    say(result.payload?.directory_removed === false
      ? `Session ${wb.sessionId} ended; its temporary files are removed when the backend stops.`
      : `Session ${wb.sessionId} ended: its temporary journal was deleted.`, "ok");
    forget();
    await loadStatus();
  },
  async terms() { await write("reference-terms", termsBody(), "terms", "Reference terms saved for this session."); },
  async evidence() { await write("evidence", evidenceBody(), "evidence", "Evidence recorded as PROVISIONAL. It is not used until approved."); },
  async holding() { await write("holding", holdingBody(), "holding", "Holding assumption recorded as PROPOSED. It is not used until approved."); },
  async approve(recordId) { await decide(recordId, "APPROVED"); },
  async reject(recordId) { await decide(recordId, "REJECTED"); },
};

async function write(route, body, form, success) {
  const result = await request("POST", `${BASE}/${wb.sessionId}/${route}`, body);
  if (result.error) return refused(result.error);
  delete wb.drafts[form];
  say(result.payload?.duplicate ? "An identical record already exists: nothing new was written." : success, "ok");
  await loadReview();
}

async function decide(recordId, decision) {
  const form = `decide-${recordId}`;
  const v = values(form);
  const body = { decision, reason: v.reason ?? "" };
  if (decision === "APPROVED") body.confirmed_value = v.confirmed_value ?? "";
  const result = await request("POST", `${BASE}/${wb.sessionId}/records/${recordId}/decision`, body);
  if (result.error) return refused(result.error);
  delete wb.drafts[form];
  say(`${decision === "APPROVED" ? "Approved" : "Rejected"} in the temporary journal only. Production is unchanged.`, "ok");
  await loadReview();
}

// ------------------------------------------------------------------ rendering
function chip(text, tone = "") {
  return `<span class="field-chip ${esc(tone)}">${esc(pretty(text))}</span>`;
}
const STATE_TONE = { APPROVED: "validation verified", RECORDED: "unverified", EXPIRED: "invalid", REJECTED: "invalid", INVALIDATED: "invalid", SUPERSEDED: "unavailable" };
const ASSESS_TONE = { VERIFIED: "validation verified" };

function banner() {
  const s = wb.status;
  const disabled = s ? s.production_writes_enabled === false && s.production_writes === "disabled" : null;
  return `<div class="wb-banner" id="wb-banner" data-production-writes="${disabled === null ? "unknown" : disabled ? "disabled" : "ENABLED"}">
    <strong>${esc(s?.label || "COST EVIDENCE WORKBENCH — TEMPORARY JOURNALS ONLY")}</strong>
    <span>Production writes: <b>${disabled === null ? "not yet established" : disabled ? "DISABLED" : "REPORTED ENABLED: do not use"}</b> · mode ${esc(s?.mode || "—")}</span>
    <p>${esc(s?.note || "Records and decisions here go to throw-away journals and never reach production.")}</p>
  </div>`;
}

function termsForm() {
  const instruments = wb.status?.instruments || [];
  return `<form class="wb-form" id="wb-terms-form" data-wb-submit="terms"><h4>Reference broker terms <small>operator-entered · no MT5 read</small></h4>
    <div class="wb-grid">
      ${select("terms", "symbol", "Instrument", instruments.map((s) => [s, s]), instruments[0])}
      ${field("terms", "fingerprint", "Broker-terms fingerprint", { placeholder: "sha256:<64 hex digits>" })}
      ${field("terms", "contract_size", "Contract size (units per lot)", { placeholder: "1000" })}
      ${field("terms", "digits", "Quote digits", { placeholder: "5", hint: "pips convert only for 3- or 5-digit quotes" })}
    </div><button class="button" type="submit"${wb.busy ? " disabled" : ""}>Save reference terms</button></form>`;
}

function evidenceForm() {
  const instruments = wb.status?.instruments || [];
  const rows = instruments.map((s) => `<div class="wb-instrument"><label><input type="checkbox" name="use_${esc(s)}" data-wb-form="evidence"${wb.drafts.evidence?.[`use_${s}`] === true ? " checked" : ""}> ${esc(s)}</label>${field("evidence", `fp_${s}`, `${s} broker-terms fingerprint`, { placeholder: "sha256:<64 hex digits>" })}</div>`).join("");
  return `<form class="wb-form" id="wb-evidence-form" data-wb-submit="evidence"><h4>Record cost evidence <small>always recorded PROVISIONAL · account ${esc(wb.status?.account_type || "—")}</small></h4>
    <div class="wb-grid">
      ${select("evidence", "component", "Component", [["commission", "Commission"], ["slippage", "Slippage"]], "commission")}
      ${field("evidence", "value", "Value", { placeholder: "0.035" })}
      ${select("evidence", "currency", "Currency", [["", "none (slippage)"], ["USD", "USD"], ["USC", "USC"]], "")}
      ${select("evidence", "unit", "Unit", [["amount_per_lot", "amount per lot"], ["pips", "pips"], ["points", "points"]], "amount_per_lot")}
      ${select("evidence", "basis", "Basis", [["per_side", "per side"], ["round_trip", "round trip"]], "per_side")}
      ${field("evidence", "lot_units", "Lot size (units)", { placeholder: "1000", hint: "commission only" })}
      ${field("evidence", "source_reference", "Source reference (provenance)", { placeholder: "document, page, URL or statement id" })}
      ${field("evidence", "source_description", "Source description", { placeholder: "what the source states" })}
      ${field("evidence", "evidence_date", "Evidence date (UTC)", { placeholder: "2026-12-01T09:00:00Z" })}
      ${field("evidence", "effective_utc", "Effective from (UTC)", { placeholder: "2026-12-01T09:00:00Z" })}
      ${field("evidence", "supersedes", "Supersedes record (optional)", { placeholder: "record id" })}
    </div><fieldset class="wb-instruments"><legend>Covered instruments and their broker-terms fingerprints</legend>${rows}</fieldset>
    <button class="button" type="submit"${wb.busy ? " disabled" : ""}>Record evidence</button></form>`;
}

function holdingForm() {
  const frames = wb.status?.holding_timeframes || ["H1", "H4", "D1"];
  return `<form class="wb-form" id="wb-holding-form" data-wb-submit="holding"><h4>Record a holding-period assumption <small>${esc(frames.join(" / "))} only · recorded PROPOSED · no M15</small></h4>
    <div class="wb-grid">
      ${select("holding", "timeframe", "Timeframe", frames.map((f) => [f, f]), frames[0])}
      ${field("holding", "max_hours", "Maximum holding (hours)", { placeholder: "24" })}
      ${field("holding", "rationale", "Rationale", { placeholder: "why this period" })}
      ${field("holding", "policy_version", "Policy version", { placeholder: "e.g. holding-v1" })}
      ${field("holding", "effective_utc", "Effective from (UTC)", { placeholder: "2026-12-01T09:00:00Z" })}
      ${field("holding", "supersedes", "Supersedes record (optional)", { placeholder: "record id" })}
    </div><button class="button" type="submit"${wb.busy ? " disabled" : ""}>Record holding assumption</button></form>`;
}

// The value the operator must type back: shown as a FORMAT (number masked), never pre-filled.
// The figure to type is the result of the conversion steps the operator has just checked.
const confirmFormat = (text) => (text ? String(text).replace(/^-?[\d.]+(e[-+]?\d+)?/i, "N") : null);

function decisionControls(item) {
  if (CLOSED.has(item.effective_state)) return `<p class="wb-closed">No further decision: the record is ${esc(pretty(item.effective_state))}.</p>`;
  const form = `decide-${item.id}`;
  const format = confirmFormat(item.confirmation);
  const typed = format
    ? field(form, "confirmed_value", "Type the converted value to approve", { placeholder: format, hint: `format: ${format} (from the conversion steps above)` })
    : `<p class="wb-unconvertible">Approval unavailable: the value cannot be converted yet (see exclusions).</p>`;
  return `<div class="wb-decide" data-record="${esc(item.id)}">${typed}
    ${field(form, "reason", "Reason (required)", { placeholder: "what you checked" })}
    <div class="wb-buttons"><button class="button primary" type="button" data-wb-action="approve" data-record="${esc(item.id)}"${wb.busy || !format ? " disabled" : ""}>Approve (temporary)</button>
    <button class="button" type="button" data-wb-action="reject" data-record="${esc(item.id)}"${wb.busy ? " disabled" : ""}>Reject</button></div></div>`;
}

function recordCard(item) {
  const r = item.record || {};
  const valueText = item.kind === "holding"
    ? `${esc(r.value)} hours per position · ${esc(item.timeframe || r.timeframe || "")}`
    : `${esc(r.value)} ${esc(r.currency || "")} ${esc(pretty(r.unit))} · ${esc(pretty(r.basis))}${r.lot_units ? ` · lot ${esc(r.lot_units)} units` : ""}`;
  const terms = Object.entries(item.instrument_terms || {}).map(([s, t]) => `${esc(s)}: ${chip(t, t === "MATCH" ? "validation verified" : "invalid")}`).join(" ");
  const assessments = (item.assessments || []).map((a) => `<li data-instrument="${esc(a.instrument)}">${esc(a.instrument)} ${chip(a.status, ASSESS_TONE[a.status] || "invalid")}${a.reason ? ` <span class="wb-reason">${esc(a.reason)}</span>` : ""}</li>`).join("");
  const exclusions = (item.exclusions || []).map((e) => `<li data-code="${esc(e.code)}"><b>${esc(e.code)}</b> ${esc(e.reason)}</li>`).join("");
  const steps = (item.conversion?.steps || []).map((s) => `<li>${esc(s)}</li>`).join("");
  const decisions = (item.decisions || []).map((d) => `<li>${esc(d.decided_utc)} · ${chip(d.decision, STATE_TONE[d.decision] || "")} by ${esc(d.actor)}: ${esc(d.reason)}${d.confirmed_value ? ` (typed: ${esc(d.confirmed_value)})` : ""}</li>`).join("");
  return `<article class="wb-record" data-record-id="${esc(item.id)}" data-state="${esc(item.effective_state)}" data-kind="${esc(item.kind)}">
    <header><span class="wb-kind">${esc(pretty(item.kind))}</span> ${chip(item.effective_state, STATE_TONE[item.effective_state] || "")} <code>${esc(item.id)}</code>${item.evidence_class ? ` ${item.evidence_class === "production" ? chip("non-synthetic source") : chip("synthetic — never production", "invalid")}` : ""}</header>
    <dl class="wb-facts">
      <dt>Value</dt><dd>${valueText}</dd>
      ${item.kind === "holding" ? `<dt>Rationale</dt><dd>${esc(r.rationale)} · policy ${esc(r.policy_version)}</dd>` : `<dt>Instruments</dt><dd>${esc((r.instruments || []).join(", "))} · account ${esc(r.account_type)}</dd>
      <dt>Provenance</dt><dd>${esc(r.source_reference)} — ${esc(r.source_description)}</dd>
      <dt>Evidence date</dt><dd>${esc(r.evidence_date)}</dd>
      <dt>Broker terms</dt><dd>${terms || "none recorded"}</dd>`}
      <dt>Effective from</dt><dd>${esc(r.effective_utc)}</dd>
      <dt>Recorded</dt><dd>${esc(item.recorded_utc)} by ${esc(item.actor)} as ${esc(item.recorded_status)}</dd>
      <dt>Approved</dt><dd>${esc(item.approved_at_utc || "not approved")}</dd>
      <dt>Expires</dt><dd>${esc(item.expires_utc || "—")}</dd>
    </dl>
    <div class="wb-columns">
      <div><h5>Conversion</h5>${steps ? `<ol class="wb-steps">${steps}</ol>` : "<p>not convertible</p>"}</div>
      <div><h5>Assessment per instrument</h5>${assessments ? `<ul class="wb-assessments">${assessments}</ul>` : "<p>—</p>"}</div>
      <div><h5>Exclusions</h5>${exclusions ? `<ul class="wb-exclusions">${exclusions}</ul>` : "<p>none</p>"}</div>
    </div>
    ${decisions ? `<h5>Decisions (append-only)</h5><ul class="wb-decisions">${decisions}</ul>` : ""}
    ${decisionControls(item)}
  </article>`;
}

function gatePanel(gate) {
  if (!gate) return "";
  const warnings = (gate.reference_terms_warnings || []).map((w) => `<li data-code="${esc(w.code)}"><b>${esc(w.code)}</b> <code>${esc(w.record_id)}</code> ${esc(w.reason)}</li>`).join("");
  const components = (gate.components || []).map((c) => `<li>${esc(c.component)} · ${esc((c.instruments || []).join(", "))} · ${esc(c.value)} ${esc(c.currency || "")} ${esc(pretty(c.unit))}</li>`).join("");
  return `<section class="wb-gate" id="wb-gate" data-applies-to-production="${gate.applies_to_production === false ? "false" : "UNKNOWN"}"><h4>Gate simulation <small>${esc(gate.label)} · applies to production: ${gate.applies_to_production === false ? "NO" : "unknown"}</small></h4>
    <p>Status ${chip(gate.status || "—", gate.configured && !warnings ? "validation verified" : "unverified")}${gate.reason ? ` · ${esc(gate.reason)}` : ""}</p>
    ${warnings ? `<p class="wb-warning">Approved records the reference terms now make unusable:</p><ul class="wb-gate-warnings" id="wb-gate-warnings">${warnings}</ul>` : ""}${components ? `<ul>${components}</ul>` : "<p>No component would be supplied.</p>"}</section>`;
}

function auditPanel(audit) {
  if (!audit) return "";
  const chain = audit.chain || {};
  const rows = (audit.entries || []).map((e) => `<tr><td>${esc(e.seq)}</td><td>${esc(e.recorded_utc)}</td><td>${esc(e.actor)}</td><td>${esc(e.action)}</td><td><code>${esc(e.record_id)}</code></td></tr>`).join("");
  return `<section class="wb-audit" id="wb-audit" data-chain-valid="${chain.valid === true ? "true" : "false"}"><h4>Audit trail <small>append-only · chain ${chain.valid === true ? "verified" : `NOT VERIFIED${chain.problem ? `: ${esc(chain.problem)}` : ""}`} · ${esc(chain.rows ?? 0)} rows</small></h4>
    <div class="table-scroll"><table class="data-table"><thead><tr><th>Seq</th><th>Recorded (UTC)</th><th>Actor</th><th>Action</th><th>Record</th></tr></thead><tbody>${rows || `<tr><td class="table-empty" colspan="5">No entries yet</td></tr>`}</tbody></table></div></section>`;
}

function body() {
  if (!wb.status) return `<p class="wb-loading">Loading the workbench status…</p>`;
  if (!wb.sessionId) {
    return `<p>Start a temporary session to record and review evidence. Every session is a separate throw-away journal; it is deleted when the backend stops.</p>
      <button class="button primary" type="button" data-wb-action="start"${wb.busy ? " disabled" : ""}>Start temporary session</button>`;
  }
  const review = wb.review;
  const records = review?.records || [];
  const terms = Object.entries(review?.reference_terms || {}).map(([s, t]) => `<li>${esc(s)}: ${esc(t.fingerprint)} · ${esc(t.contract_size)} units · ${esc(t.digits)} digits</li>`).join("");
  return `<div class="wb-session" id="wb-session" data-session-id="${esc(wb.sessionId)}">Session <code>${esc(wb.sessionId)}</code> · journal ${esc(review?.session?.store_state || "—")} · evaluated ${esc(review?.evaluated_at_utc || "—")}
      <button class="button" type="button" data-wb-action="refresh"${wb.busy ? " disabled" : ""}>Refresh</button>
      <button class="button" type="button" data-wb-action="close"${wb.busy ? " disabled" : ""}>End session</button></div>
    ${terms ? `<ul class="wb-terms">${terms}</ul>` : `<p class="wb-terms-empty">No reference terms: instruments cannot be assessed against broker terms.</p>`}
    ${termsForm()}${evidenceForm()}${holdingForm()}
    <section class="wb-records" id="wb-records"><h4>Records <small>${records.length}</small></h4>${records.length ? records.map(recordCard).join("") : `<p class="table-empty">No records in this session.</p>`}</section>
    ${gatePanel(review?.gate_simulation)}${auditPanel(review?.audit)}`;
}

export function workbenchSection() {
  if (!wb.status && !wb.loading) {
    wb.loading = true;
    loadStatus().finally(() => { wb.loading = false; paint(); });
  }
  return `<section class="panel cost-workbench" id="cost-workbench" data-mode="temporary_only" aria-busy="${wb.busy}"><div class="panel-head"><span class="panel-title">Cost evidence workbench</span><span class="field-chip unverified">TEMPORARY ONLY</span></div>
    <div class="wb-body">${banner()}<div class="wb-message ${esc(wb.tone)}" id="wb-message" role="status" aria-live="polite">${esc(wb.message || "")}</div><div id="wb-content">${body()}</div></div></section>`;
}

function paint() {
  const section = document.querySelector("#cost-workbench");
  if (section) section.outerHTML = workbenchSection();
}

// ------------------------------------------------------------------ events (scoped to the workbench)
function remember(event) {
  const input = event.target.closest?.("[data-wb-form]");
  if (!input || !input.closest("#cost-workbench")) return;
  const form = input.dataset.wbForm;
  wb.drafts[form] = wb.drafts[form] || {};
  wb.drafts[form][input.name] = input.type === "checkbox" ? input.checked : input.value;
}
document.addEventListener("input", remember);
document.addEventListener("change", remember);
document.addEventListener("submit", (event) => {
  const form = event.target.closest?.("[data-wb-submit]");
  if (!form || !form.closest("#cost-workbench")) return;
  event.preventDefault();
  const action = ACTIONS[form.dataset.wbSubmit];
  if (action) act(() => action());
});
document.addEventListener("click", (event) => {
  const button = event.target.closest?.("[data-wb-action]");
  if (!button || !button.closest("#cost-workbench") || button.disabled) return;
  const action = ACTIONS[button.dataset.wbAction];
  if (action) act(() => action(button.dataset.record));
});
