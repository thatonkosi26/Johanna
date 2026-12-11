// B7.2 System Control Centre (read-only) and the shared operations snapshot.
// One request feeds the Overview status band, this screen, Positions & Reconciliation and
// Evidence & Costs: GET /api/operations/readiness (diagnostic, no MT5 read, no journal write).
// It is fetched when one of those screens opens or on "Refresh status" -- never polled -- and
// nothing on these screens enables, approves, confirms or restores anything.
import { state } from "../shared/state.js";
import { emptyState, esc, pageHeading, pretty, setInner, stampSeconds } from "../shared/format.js";
import { malformed, tradeGet } from "../shared/api.js";
import { isAdmin } from "../shared/session.js";
import {
  checkVocabulary, costTermsValue, executionValue, inactivePanel, journalValue, opsChip,
  schedulerValue, schemaValue, statusBand, unattendedValue,
} from "../shared/components.js";

// Screens that show operations data register a partial re-render here (no full page render, so
// charts and form inputs are not rebuilt when the snapshot arrives).
export const opsViews = {};

export async function loadOps() {
  const seq = ++state.ops.seq;
  // The readiness snapshot is an administrator endpoint; a trader is told so, without a request.
  if (!isAdmin()) {
    state.ops.error = { reason: "restricted", message: "Operational readiness is shown to administrators." };
    opsViews[state.page]?.();
    return;
  }
  const result = await tradeGet("/api/operations/readiness");
  if (seq !== state.ops.seq) return;
  if (result.error || !Array.isArray(result.payload?.checks)) {
    state.ops.error = result.error ?? malformed();
  } else {
    state.ops.readiness = result.payload;
    state.ops.error = null;
    state.ops.receivedAt = Date.now();
  }
  opsViews[state.page]?.();
}

export const OPS_PAGES = new Set(["market-ops", "control", "positions", "evidence"]);

// Monitoring state as reported by the backend (installed tables + enabled flag).
export function monitoringValue() {
  const monitoring = state.ops.readiness?.services?.monitoring;
  if (!monitoring) return state.ops.error || state.ops.readiness ? "UNAVAILABLE" : "NOT CHECKED";
  if (monitoring.enabled === true) return "ACTIVE";
  if (monitoring.installed === false) return "NOT AVAILABLE";
  return "INACTIVE";
}

export function notificationsValue() {
  const notifications = state.ops.readiness?.services?.notifications;
  if (!notifications) return state.ops.error || state.ops.readiness ? "UNAVAILABLE" : "NOT CHECKED";
  return notifications.automatic === true ? "ACTIVE" : "INACTIVE";
}

const rows = (items) => `<div class="info-list">${items.map(([label, value, id]) => `<div class="info-row"${id ? ` id="${esc(id)}"` : ""}><span>${esc(label)}</span><strong>${value}</strong></div>`).join("")}</div>`;
const panel = (title, meta, body, id = "") => `<section class="panel"${id ? ` id="${esc(id)}"` : ""}><div class="panel-head"><span class="panel-title">${esc(title)}</span><span class="panel-meta">${esc(meta)}</span></div>${body}</section>`;
const unavailable = (what) => state.ops.error
  ? emptyState(`${what} unavailable`, state.ops.error.message || "The readiness request failed.", "error-state")
  : emptyState("Checking", "Waiting for the readiness assessment.");

function readinessSection(r) {
  if (!r) return panel("System checks", "", unavailable("Readiness"), "readiness-panel");
  const checks = r.checks.map((c) => {
    const detail = c.detail && typeof c.detail === "object"
      ? Object.entries(c.detail).filter(([, v]) => v !== null && typeof v !== "object").map(([k, v]) => `${pretty(k)} ${v}`).join(" · ")
      : String(c.detail ?? "");
    return `<tr data-readiness-check="${esc(c.check)}"><td>${esc(pretty(c.check))}</td><td>${opsChip(checkVocabulary(c.status), { field: "check" })}</td><td>${esc(detail)}</td><td>${esc(c.remediation ?? "—")}</td></tr>`;
  }).join("");
  return panel("System checks", "", `${rows([
    ["Manual operation", opsChip(r.manual_operation === "ok" ? "OK" : "ATTENTION"), "readiness-manual"],
    ["Unattended operation", opsChip(unattendedValue()), "readiness-unattended"],
    ["Assessed", esc(stampSeconds(r.checked_at_utc))],
  ])}
    <div class="table-scroll"><table class="data-table" id="readiness-checks"><thead><tr><th>Check</th><th>Status</th><th>Detail</th><th>Remediation</th></tr></thead><tbody>${checks}</tbody></table></div>`, "readiness-panel");
}

// Service states. "live" values come from the readiness response; "by design" rows have no
// status API in this version and are stated as fixed facts of the current release.
export function serviceRows() {
  const r = state.ops.readiness;
  const notifications = r?.services?.notifications;
  return [
    ["execution", "Automatic trading", executionValue(), "live · status and readiness", "Johanna does not place trades by itself. Traders place their own orders."],
    ["scheduler", "Automatic scanning (research)", schedulerValue(), "live · readiness", "Background analysis for research. It never places orders and cannot be switched on from here."],
    ["monitoring", "Automatic broker checks", monitoringValue(), "live · readiness", "Johanna does not watch the broker account in the background."],
    ["reconciliation", "Matching trades with the broker", monitoringValue() === "ACTIVE" ? "ACTIVE" : monitoringValue() === "INACTIVE" ? "INACTIVE" : monitoringValue(), "live · follows monitoring", "Done on request from Orders & Reconciliation."],
    ["notifications", "Notifications", notificationsValue(), "live · readiness", notifications?.external_delivery && !String(notifications.external_delivery).startsWith("none") ? `Sent by ${notifications.external_delivery}.` : "Nothing is sent outside Johanna."],
    ["costs", "Trading costs", costTermsValue(), "live · readiness", "Costs are not approved yet, so suggestions come without a trade size."],
    ["backups", "Automatic backups", "DISABLED", "by design · no status API yet", "Not scheduled in this version. Johanna backs up its journal before an upgrade."],
    ["evidence", "Automatic cost recording", "INACTIVE", "by design · no status API yet", "Cost evidence is collected manually."],
    ["linking", "Linking trades to decisions", "INACTIVE", "by design · endpoint answers 403", "Not switched on in this version."],
  ];
}

function servicesSection() {
  const body = `<div class="table-scroll"><table class="data-table" id="service-status"><thead><tr><th>Feature</th><th>State</th><th>What it means</th></tr></thead><tbody>${serviceRows().map(([key, label, value, source, note]) => `<tr data-service="${esc(key)}" title="${esc(`Source: ${source}`)}"><td>${esc(label)}</td><td>${opsChip(value, { field: key })}</td><td>${esc(note)}</td></tr>`).join("")}</tbody></table></div>
    <div class="panel-note account-note">Nothing can be switched on from this page.</div>`;
  return panel("What's switched on", "", body, "service-panel");
}

// Plain sentences for what automatic trading still needs (the backend's codes; its own wording
// is kept as the tooltip, with the runbook section).
const NEEDS = {
  scheduler_disabled: "Automatic scanning switched on (an owner decision).",
  costs_unverified: "Approved trading costs: commission, slippage and holding time.",
  monitoring_not_activated: "Automatic broker checks switched on.",
  notifications_not_activated: "Notifications that reach you outside Johanna.",
  execution_disabled: "Permission for Johanna to send orders. Manual trading only in this version.",
  schema_not_current: "The journal upgraded to the current version.",
  mt5_unavailable: "A working MetaTrader 5 connection.",
};

function overviewSection(r) {
  if (!r) return panel("Overview", "", unavailable("Status"), "control-summary");
  const failing = r.checks.filter((c) => c.status !== "ok");
  const needs = r.unattended_blocking_reasons ?? [];
  const lines = [
    [failing.length ? "bad" : "ok", failing.length ? `${failing.length} system check${failing.length === 1 ? "" : "s"} need attention: ${failing.map((c) => pretty(c.check)).join(", ")}.` : `Johanna is working normally. All ${r.checks.length} system checks pass.`],
    [r.manual_operation === "ok" ? "ok" : "warn", r.manual_operation === "ok" ? "Manual trading is available to traders with permission." : "Manual trading needs attention."],
    ["idle", needs.length ? `Automatic trading is not available yet (${needs.length} thing${needs.length === 1 ? "" : "s"} missing, listed below).` : "Nothing is missing for automatic trading."],
  ];
  const list = needs.map((b) => `<li data-readiness-blocker="${esc(b.code)}" title="${esc(`${b.reason} · ${b.remediation}`)}">${esc(NEEDS[b.code] ?? b.reason)}</li>`).join("");
  return panel("Overview", `Checked ${stampSeconds(r.checked_at_utc)}`, `<ul class="acct-status" id="control-overview">${lines.map(([tone, text]) => `<li class="acct-${tone === "bad" ? "bad" : tone === "warn" ? "warn" : tone === "ok" ? "ok" : "idle"}">${esc(text)}</li>`).join("")}</ul>
    ${needs.length ? `<div class="panel-note" id="readiness-blockers"><strong>What automatic trading still needs</strong><ul>${list}</ul></div>` : ""}`, "control-summary");
}

function journalSection(r) {
  if (!r) return panel("Journal and schema", "READ-ONLY", unavailable("Journal status"), "journal-panel");
  const j = r.journal ?? {};
  const audit = r.checks.find((c) => c.check === "audit_chain")?.detail ?? {};
  const journal = journalValue();
  const schema = schemaValue();
  const pairs = j.backup_pair_evidence ? ` (validated now ${j.backup_pair_evidence.validated_now}, reused ${j.backup_pair_evidence.reused})` : "";
  return panel("Journal and schema", "READ-ONLY", rows([
    ["Journal", `${opsChip(journal.value)} <span class="muted">${esc(journal.detail)}</span>`, "control-journal"],
    ["Schema", `${opsChip(schema.value, { tone: schema.tone })} <span class="muted">${esc(schema.detail)}</span>`, "control-schema"],
    ["Pending schema change", esc(j.staged_schema ?? "—")],
    ["Audit chain", audit.valid === true ? `${opsChip("OK")} ${esc(audit.rows ?? "")} rows · ${esc(audit.mode ?? "")} check` : opsChip(audit.valid === false ? "ATTENTION" : "NOT CHECKED"), "control-audit"],
    ["Key", esc(pretty(j.key_status ?? "—"))],
    ["Valid backup pairs", `${esc(j.valid_backup_pairs ?? "—")}${esc(pairs)}`, "control-backup-pairs"],
  ]), "journal-panel");
}

function schedulerSection(r) {
  const s = r?.scheduler;
  if (!s) return panel("Scheduler", "READ-ONLY", unavailable("Scheduler status"), "scheduler-panel");
  return panel("Scheduler", "READ-ONLY", `${rows([
    ["State", `${opsChip(schedulerValue())} <span class="muted">${esc(pretty(s.state))}</span>`, "control-scheduler"],
    ["Health", esc(pretty(s.health ?? "—"))],
    ["Pending / running windows", `${esc(s.pending ?? 0)} / ${esc(s.running ?? 0)}`],
    ["Consecutive errors", esc(s.consecutive_errors ?? 0)],
  ])}<div class="panel-note account-note" id="scheduler-readonly">The shadow scheduler evaluates closed candles in the background for research only; it never places orders. Activation requires separate approval — this application has no control for it.</div>`, "scheduler-panel");
}

function notificationsSection() {
  return inactivePanel("Notifications", notificationsValue(), "Nothing is created or sent automatically, and nothing leaves Johanna.", "notifications-panel");
}

function backupsSection(r) {
  const pairs = r?.journal?.valid_backup_pairs;
  return panel("Backups and recovery", "READ-ONLY", `${rows([
    ["Automatic backups", `${opsChip("DISABLED")} <span class="muted">no schedule exists in this version</span>`, "control-auto-backups"],
    ["Verified recovery points", pairs == null ? opsChip("NOT CHECKED") : `${esc(pairs)} valid backup pair${pairs === 1 ? "" : "s"}`],
    ["Backup history, verification and restore rehearsal", opsChip("NOT AVAILABLE"), "control-backup-api"],
  ])}<div class="panel-note account-note">There is no backup status API yet; restore remains a documented manual procedure. No backup, prune or restore action exists here.</div>`, "backups-panel");
}

function restrictionsSection() {
  const items = [
    "Johanna never sends an order by itself. Manual orders need a trader's permission and confirmation, and sending them is not switched on in this version.",
    "MetaTrader 5 is only read, never changed.",
    "An opportunity is a suggestion, not an approved trade.",
    "Unknown trading costs are never counted as zero.",
    "Open (floating) results are never reported as realised.",
    "Automatic trading stays off while anything above is missing.",
  ];
  return panel("Ground rules", "", `<ul class="restriction-list" id="restrictions">${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`, "restrictions-panel");
}

// Redesign 2026-12-10: overview, what is switched on, ground rules; the detailed panels follow
// once, in "Technical details" (each fact appears once on the page).
export function controlContent() {
  const r = state.ops.readiness;
  const open = state.ops.technicalOpen === true;
  return `${statusBand("status-band")}<div class="control-main">${overviewSection(r)}${servicesSection()}${restrictionsSection()}</div>
    <details class="disclosure" id="control-technical"${open ? " open" : ""}><summary>Technical details</summary>
      <div class="control-grid">${readinessSection(r)}${journalSection(r)}${schedulerSection(r)}${notificationsSection()}${backupsSection(r)}</div></details>`;
}

export function controlPage() {
  return `${pageHeading("System & Safeguards", "Is Johanna working, what is switched on, and the rules it always follows")}<div id="control-content">${controlContent()}</div>`;
}

document.addEventListener("toggle", (event) => {
  if (event.target?.id === "control-technical") state.ops.technicalOpen = event.target.open;
}, true);

opsViews.control = () => setInner(document.querySelector("#control-content"), controlContent());
