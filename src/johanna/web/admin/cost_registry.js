// M-7 trading-cost evidence and approval (owner; 2026-12-10). The operator side of the production
// cost-policy registry (GET/POST /api/workspace/costs/evidence): the evidence already held by the
// project (with its real class, source and original timestamps), recording, and the owner's
// explicit approval of the exact converted value. Recording is never approval; an approval lasts
// 30 days and is renewed by approving again; nothing unapproved reaches the Risk Engine; missing
// costs are never zero. This page decides nothing: the backend validates every step.
import { esc } from "../shared/format.js";
import { closeDialog, openDialog, toast } from "../shared/ui.js";
import { failure, wsGet, wsPost } from "../shared/workspace.js";

const reg = { data: null, error: null, loading: false, draft: null };
const CLASS_TONE = { broker_document: "ok", raw_observation: "ok", documented_claim: "warn", assumption: "warn", unclassified: "bad" };
const CLASS_WORD = { broker_document: "Broker document", raw_observation: "Raw observation", documented_claim: "Documented claim", assumption: "Assumption", unclassified: "Unclassified" };
const STATE_TONE = { APPROVED: "ok", RECORDED: "warn", EXPIRED: "bad", REJECTED: "bad", INVALIDATED: "bad", SUPERSEDED: "" };
const INSTRUMENTS = ["EURUSDc", "GBPUSDc", "USDJPYc"];
const day = (iso) => (iso ? esc(String(iso).slice(0, 10)) : "—");
const pill = (text, tone = "") => `<span class="tr-pill ${tone}">${esc(text)}</span>`;
const value = (r) => `${esc(r.value)}${r.currency ? ` ${esc(r.currency)}` : ""} ${esc(String(r.unit ?? "").replaceAll("_", " "))} · ${esc(String(r.basis ?? "").replace("_", " "))}`;

// Reads can overlap (a page render and a decision both reload); only the newest answer is
// painted, so a slow read started before a decision can never show the pre-decision state.
let sequence = 0;
export async function loadCostRegistry() {
  const mine = ++sequence;
  reg.loading = true;
  const result = await wsGet("/costs/evidence");
  if (mine !== sequence) return;
  reg.loading = false;
  reg.data = result.ok ? result.payload : null;
  reg.error = result.ok ? null : failure(result, "The cost registry could not be read.");
  paint();
}

function paint() {
  const host = document.querySelector("#cost-approval");
  if (host) host.outerHTML = registrySection();
}

function summary(d) {
  const approved = d.records.filter((r) => r.effective_state === "APPROVED");
  const kinds = new Set(approved.map((r) => r.kind));
  if (d.registry_status !== "installed") return pill("UNAVAILABLE", "bad") + ` <span class="muted">The cost registry cannot be read, so no cost reaches the Risk Engine.</span>`;
  const missing = ["commission", "slippage"].filter((k) => !kinds.has(k));
  return `${pill(`${approved.length} approved`, approved.length ? "ok" : "warn")} ${pill(`${d.records.length} recorded`)}
    <span class="muted">${missing.length ? `Not approved: ${esc(missing.join(" and "))}. Until both are approved every proposal stays unverified on costs and carries no trade size. Missing costs are never counted as zero.` : "Commission and slippage are approved. The Risk Engine still checks every proposal."}</span>`;
}

function catalogueTable(d) {
  const rows = d.catalogue.map((c) => `<tr data-catalogue="${esc(c.id)}">
      <td><strong>${esc(c.topic)}</strong><br>${pill(CLASS_WORD[c.class] ?? c.class, CLASS_TONE[c.class] ?? "")}</td>
      <td>${esc(c.value)}<br><small class="muted">${esc(c.observed)}</small></td>
      <td><small>${esc(c.status)}</small><br><small class="muted">Source: ${esc(c.source)}</small></td>
      <td><small>${esc(c.production)}</small>${c.template ? `<br><button class="text-link" type="button" data-cost-template="${esc(c.id)}">Record this…</button>` : ""}</td></tr>`).join("");
  return `<div class="table-scroll"><table class="data-table compact-table" id="cost-catalogue"><thead><tr><th>Evidence</th><th>Value and when</th><th>Status</th><th>Use in production</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function recordsTable(d) {
  if (!d.records.length) return `<p class="muted" id="cost-records-empty">Nothing recorded yet. Nothing is approved.</p>`;
  const rows = d.records.map((r) => {
    const rec = r.record ?? {};
    const state = r.effective_state;
    const actions = ["RECORDED", "APPROVED", "EXPIRED"].includes(state)
      ? `<button class="text-link" type="button" data-cost-review="${esc(r.id)}">${state === "RECORDED" ? "Review and approve…" : state === "EXPIRED" ? "Renew…" : "Review…"}</button>`
      : "";
    return `<tr data-cost-record="${esc(r.id)}" data-cost-state="${esc(state)}">
      <td><strong>${esc(r.kind)}</strong><br>${pill(CLASS_WORD[r.evidence_class] ?? r.evidence_class, CLASS_TONE[r.evidence_class] ?? "")}</td>
      <td>${value(rec)}<br><small class="muted">${esc((rec.instruments ?? []).join(", "))}</small></td>
      <td>Evidence ${day(rec.evidence_date)}<br><small class="muted">Recorded ${day(r.recorded_utc)}</small></td>
      <td>${pill(state, STATE_TONE[state] ?? "")}${r.expires_utc ? `<br><small class="muted">${state === "EXPIRED" ? "Expired" : "Expires"} ${day(r.expires_utc)}</small>` : ""}</td>
      <td>${actions}</td></tr>`;
  }).join("");
  return `<div class="table-scroll"><table class="data-table compact-table" id="cost-records"><thead><tr><th>Cost</th><th>Value</th><th>Dates</th><th>State</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function recordForm(draft) {
  const t = draft ?? {};
  const opt = (name, list, current) => `<select class="select" name="${name}">${list.map(([v, l]) => `<option value="${esc(v)}"${String(current ?? "") === String(v) ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const field = (label, inner, hint = "") => `<label class="rp-field"><span class="field-label">${esc(label)}</span>${inner}${hint ? `<small class="field-help">${esc(hint)}</small>` : ""}</label>`;
  return `<form id="cost-record-form" class="rp-form" novalidate>
    ${field("Cost", opt("kind", [["commission", "Commission"], ["slippage", "Slippage"]], t.kind))}
    ${field("Kind of evidence", opt("evidence_class", Object.entries(CLASS_WORD).filter(([k]) => k !== "unclassified"), t.evidence_class), "Be exact: an assumption or a reported claim is not an official statement.")}
    ${field("Value", `<input class="text-input" name="value" type="number" step="any" min="0" value="${esc(t.value ?? "")}">`)}
    ${field("Unit", opt("unit", [["amount_per_lot", "Amount per lot (commission)"], ["pips", "Pips (slippage)"], ["points", "Points (slippage)"]], t.unit))}
    ${field("Charged", opt("basis", [["per_side", "Per side (each execution)"], ["round_trip", "Round trip (open and close)"]], t.basis))}
    ${field("Currency (commission only)", opt("currency", [["", "None"], ["USC", "USC"], ["USD", "USD"]], t.currency ?? ""))}
    ${field("Units per lot (commission only)", `<input class="text-input" name="lot_units" type="number" step="any" min="0" value="${esc(t.lot_units ?? "")}">`, "Must equal the instrument's contract size (1,000 on Standard Cent).")}
    <fieldset><legend>Instruments covered</legend>${INSTRUMENTS.map((s) => `<label class="check-row"><input type="checkbox" name="instruments" value="${s}"${!t.instruments || t.instruments.includes(s) ? " checked" : ""}> ${s}</label>`).join("")}</fieldset>
    ${field("Evidence date", `<input class="text-input" name="evidence_date" type="date" value="${esc(t.evidence_date ?? "")}">`, "When the evidence was obtained, not today.")}
    ${field("Source", `<input class="text-input" name="source_reference" maxlength="300" value="${esc(t.source_reference ?? "")}">`, "A document, URL or file.")}
    ${field("What the source states", `<textarea class="text-input" name="source_description" rows="3" maxlength="1000">${esc(t.source_description ?? "")}</textarea>`, "Verbatim where possible.")}
    <p class="form-error" id="cost-record-error" role="alert"></p>
    <div class="row-actions"><button class="button primary" type="submit">Record (not an approval)</button></div>
  </form>`;
}

// The two setup steps per cost (owner request 2026-12-11: "I don't see what you're referring
// to"): the next action for M-7a and M-7b as a plain button. Filling the form is still not
// recording, recording is still not approval, and approval still needs the typed-back value.
const COST_STEPS = [["commission", "M-7a", "Commission"], ["slippage", "M-7b", "Slippage"]];

function latest(d, kind) {
  const mine = d.records.filter((r) => r.kind === kind);
  return ["APPROVED", "RECORDED", "EXPIRED"].map((s) => mine.find((r) => r.effective_state === s)).find(Boolean) ?? null;
}

function stepsGuide(d) {
  const rows = COST_STEPS.map(([kind, id, label]) => {
    const r = latest(d, kind);
    const held = d.catalogue.find((c) => c.template?.kind === kind);
    const word = label.toLowerCase();
    let mark;
    let next;
    if (r?.effective_state === "APPROVED") {
      mark = pill("Done", "ok");
      next = `Approved: ${value(r.record ?? {})}. Expires ${day(r.expires_utc)}.`;
    } else if (r && r.missing_broker_terms?.length) {
      mark = pill("Record again", "bad");
      next = `The ${word} record was made while MT5 was not connected, so it cannot be approved. Open MT5, then ${held ? `<button class="button primary" type="button" data-cost-template="${esc(held.id)}">Fill in ${esc(word)} again</button>` : "record it again below"}.`;
    } else if (r) {
      mark = pill("Step 2 of 2: approve", "warn");
      next = `<button class="button primary" type="button" data-cost-review="${esc(r.id)}">${r.effective_state === "EXPIRED" ? "Renew" : "Approve"} ${esc(word)}…</button> <small class="muted">Recorded: ${value(r.record ?? {})}. In the dialog: tick the box, copy the value shown into the box, write a short reason, then Approve.</small>`;
    } else {
      mark = pill("Step 1 of 2: record", "warn");
      next = held
        ? `<button class="button primary" type="button" data-cost-template="${esc(held.id)}">Fill in ${esc(word)}</button> <small class="muted">Prepared value: ${esc(held.value)} (${esc(CLASS_WORD[held.class] ?? held.class)}). The form below opens filled in; check it, then press "Record (not an approval)".</small>`
        : `Use "Record evidence" below.`;
    }
    return `<li data-cost-step="${esc(kind)}"><strong>${esc(id)} ${esc(label)}</strong> ${mark}<div class="cost-step-next">${next}</div></li>`;
  }).join("");
  return `<ol class="cost-steps" id="cost-steps">${rows}</ol>`;
}

export function registrySection() {
  const d = reg.data;
  let body;
  if (reg.error) body = `<p class="tr-flag bad">${esc(reg.error)}</p>`;
  else if (!d) body = `<p class="muted">Reading the cost registry…</p>`;
  else {
    body = `<p class="cost-summary" id="cost-summary">${summary(d)}</p>
      ${d.registry_status === "installed" ? stepsGuide(d) : ""}
      <h3 class="section-subheading">Recorded costs</h3>${recordsTable(d)}
      <details class="disclosure" id="cost-record"${reg.draft ? " open" : ""}><summary>Record evidence</summary>${recordForm(reg.draft)}</details>
      <details class="disclosure" id="cost-evidence-held"><summary>Evidence already in Johanna (${d.catalogue.length})</summary>${catalogueTable(d)}</details>
      <p class="muted small">Spread, swap and instrument terms are read live from MT5 on every evaluation and are never recorded here. Approvals last ${esc(d.max_age_days)} days. Live broker terms available for: ${esc(d.live_terms.join(", ") || "none (MT5 not connected: a record made now cannot be approved until it is re-recorded with live terms)")}.</p>`;
  }
  return `<section class="panel" id="cost-approval"><div class="panel-head"><span class="panel-title">Trading costs (M-7)</span><span class="panel-meta">PRODUCTION REGISTRY · OWNER APPROVAL</span></div><div class="panel-body cost-registry">${body}</div></section>`;
}

function readRecordForm(form) {
  const data = new FormData(form);
  const text = (k) => String(data.get(k) ?? "").trim();
  const num = (k) => (text(k) === "" ? null : Number(text(k)));
  return {
    kind: text("kind"),
    evidence_class: text("evidence_class"),
    value: num("value"),
    unit: text("unit"),
    basis: text("basis"),
    currency: text("currency") || null,
    lot_units: num("lot_units"),
    instruments: data.getAll("instruments").map(String),
    evidence_date: text("evidence_date"),
    source_reference: text("source_reference"),
    source_description: text("source_description"),
  };
}

function reviewDialog(r) {
  const rec = r.record ?? {};
  const weak = r.evidence_class !== "broker_document";
  const blocked = r.missing_broker_terms?.length;
  openDialog({
    title: r.effective_state === "EXPIRED" ? "Renew this cost" : "Review this cost",
    body: `<dl class="cost-review">
        <dt>Cost</dt><dd>${esc(r.kind)}: ${value(rec)}</dd>
        <dt>Kind of evidence</dt><dd>${pill(CLASS_WORD[r.evidence_class] ?? r.evidence_class, CLASS_TONE[r.evidence_class] ?? "")}</dd>
        <dt>Source</dt><dd>${esc(rec.source_reference)}</dd>
        <dt>States</dt><dd>${esc(String(rec.source_description ?? "").replace(/^\[[A-Z_]+\] /, ""))}</dd>
        <dt>Evidence date</dt><dd>${day(rec.evidence_date)}</dd>
        <dt>Instruments</dt><dd>${esc((rec.instruments ?? []).join(", "))}</dd>
      </dl>
      ${weak ? `<p class="tr-flag warn" id="cost-review-warning">This is ${r.evidence_class === "assumption" ? "an assumption" : "not an official dated broker statement"}. Approving it lets the Risk Engine use it as a cost for ${esc(r.kind)} for 30 days.</p>` : ""}
      ${blocked ? `<p class="tr-flag bad">Missing live broker terms for ${esc(r.missing_broker_terms.join(", "))}: this record cannot be approved. Re-record it while MT5 is connected.</p>` : ""}
      <label class="check-row"><input type="checkbox" id="cost-ack"> I have reviewed the kind of evidence, its source and its date</label>
      <label class="field">Type the converted value exactly: <code>${esc(r.confirm_value ?? "not convertible")}</code><input class="text-input" id="cost-confirm" autocomplete="off"></label>
      <label class="field">Reason (at least 10 characters)<textarea class="text-input" id="cost-reason" rows="2"></textarea></label>
      <p class="form-error" id="cost-decision-error" role="alert"></p>`,
    actions: [["cancel", "Cancel", "ghost-button"], ["REJECTED", "Reject", "ghost-button"], ...(r.effective_state === "APPROVED" ? [["INVALIDATED", "Withdraw approval", "ghost-button"]] : []), ["APPROVED", r.effective_state === "EXPIRED" ? "Renew approval" : "Approve", "button primary"]],
    onAction: async (action, dialog) => {
      if (action === "cancel") return closeDialog();
      const error = dialog.querySelector("#cost-decision-error");
      const body = {
        decision: action,
        reason: dialog.querySelector("#cost-reason").value.trim(),
        confirmed_value: dialog.querySelector("#cost-confirm").value.trim(),
        acknowledge_provenance: dialog.querySelector("#cost-ack").checked,
      };
      const result = await wsPost(`/costs/evidence/${encodeURIComponent(r.id)}/decision`, body);
      if (!result.ok) { error.textContent = failure(result, "The decision was not recorded."); return; }
      closeDialog();
      toast(action === "APPROVED" ? "Approved for 30 days." : "Decision recorded.");
      loadCostRegistry();
    },
  });
}

document.addEventListener("click", (event) => {
  const tpl = event.target.closest("[data-cost-template]");
  if (tpl && reg.data) {
    reg.draft = reg.data.catalogue.find((c) => c.id === tpl.dataset.costTemplate)?.template ?? null;
    paint();
    document.querySelector("#cost-record")?.scrollIntoView({ block: "start" });
    return;
  }
  const review = event.target.closest("[data-cost-review]");
  if (review && reg.data) {
    const r = reg.data.records.find((x) => x.id === review.dataset.costReview);
    if (r) reviewDialog(r);
  }
});

document.addEventListener("submit", async (event) => {
  if (event.target?.id !== "cost-record-form") return;
  event.preventDefault();
  const error = document.querySelector("#cost-record-error");
  const result = await wsPost("/costs/evidence", readRecordForm(event.target));
  if (!result.ok) { error.textContent = failure(result, "The evidence was not recorded."); return; }
  reg.draft = null;
  toast(result.payload?.broker_terms_attached ? "Recorded. It is not approved yet." : "Recorded without live broker terms: it cannot be approved until re-recorded with MT5 connected.");
  loadCostRegistry();
});
