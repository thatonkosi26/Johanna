// Admin -> Users -> Audit Log: the append-only security log (actor, target, action, time).
// Read-only: the backend's store refuses UPDATE and DELETE on audit records (triggers) and the
// hash chain is verified on every read; a broken chain is shown, never hidden.
import { esc, pageHeading, stampSeconds } from "../shared/format.js";
import { adminApi, failureText } from "../shared/session.js";

export const auditState = { records: null, intact: null, broken: null, error: null, more: false, seq: 0, action: "" };
const PAGE = 100;

const ACTION_LABELS = {
  SETUP_ADMIN_CREATED: "First administrator created",
  LOGIN_SUCCEEDED: "Signed in",
  LOGIN_FAILED: "Sign-in refused",
  LOGOUT: "Signed out",
  PASSWORD_CHANGED: "Password changed",
  USER_CREATED: "Account created",
  ROLE_CHANGED: "Role changed",
  USER_SUSPENDED: "Account suspended",
  USER_REACTIVATED: "Account reactivated",
  PASSWORD_RESET: "Password reset",
  SESSIONS_REVOKED: "Sessions signed out",
};
const TONE = { LOGIN_FAILED: "warn", USER_SUSPENDED: "bad", PASSWORD_RESET: "warn", ROLE_CHANGED: "live" };
export const actionLabel = (action) => ACTION_LABELS[action] ?? String(action || "").replaceAll("_", " ").toLowerCase();

export async function loadAudit({ append = false } = {}) {
  const seq = ++auditState.seq;
  const before = append ? auditState.records?.at(-1)?.seq : null;
  const result = await adminApi.audit(PAGE, before);
  if (seq !== auditState.seq) return;
  if (result.ok) {
    const records = result.payload.records;
    auditState.records = append ? [...(auditState.records || []), ...records] : records;
    auditState.intact = result.payload.chain_intact;
    auditState.broken = result.payload.first_broken_seq;
    auditState.more = records.length === PAGE;
    auditState.error = null;
  } else {
    auditState.error = failureText(result, "The audit log could not be loaded.");
  }
  renderAudit();
  document.dispatchEvent(new CustomEvent("johanna:audit-loaded"));
}

export function renderAudit() {
  const root = document.querySelector("#audit-root");
  if (root) root.innerHTML = auditContent();
  const recent = document.querySelector("#admin-audit-recent");
  if (recent) recent.innerHTML = recentAudit();
}

export function chainBadge() {
  if (auditState.intact === null) return '<span class="status-pill off">Not checked</span>';
  return auditState.intact
    ? '<span class="status-pill ok" title="Every record is linked to the one before it; none was changed or removed.">Log untampered</span>'
    : `<span class="status-pill bad" title="A record does not match the one before it.">Log damaged at entry #${esc(auditState.broken)}</span>`;
}

export function auditPage() {
  const actions = Object.keys(ACTION_LABELS);
  return `${pageHeading("Audit Log", "Append-only record of sign-ins and account changes", chainBadge())}
    <section class="panel"><div class="panel-head"><span class="panel-title">Events</span><span class="panel-meta">NEWEST FIRST · SECRETS ARE NEVER RECORDED</span></div>
      <div class="panel-tools"><label class="form-label" for="audit-action">Event</label><select class="form-control" id="audit-action"><option value="">All events</option>${actions.map((a) => `<option value="${a}"${auditState.action === a ? " selected" : ""}>${esc(ACTION_LABELS[a])}</option>`).join("")}</select></div>
      <div id="audit-root">${auditContent()}</div>
    </section>`;
}

function detailText(detail) {
  if (!detail || typeof detail !== "object") return "";
  return Object.entries(detail).map(([key, value]) => `${key.replaceAll("_", " ")}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · ");
}

function rowsMarkup(records) {
  return records.map((r) => `<tr>
    <td class="mono">#${esc(r.seq)}</td>
    <td>${esc(stampSeconds(r.at))}</td>
    <td><span class="badge ${TONE[r.action] || ""}">${esc(actionLabel(r.action))}</span></td>
    <td>${esc(r.actor_username || "—")}</td>
    <td>${esc(r.target_username || "—")}</td>
    <td class="detail-cell">${esc(detailText(r.detail))}</td></tr>`).join("");
}

function auditContent() {
  if (auditState.error) return `<div class="empty-state error-state"><strong>Audit log unavailable</strong>${esc(auditState.error)}</div>`;
  if (!auditState.records) return `<div class="empty-state"><span class="loader"></span><strong>Loading the audit log</strong></div>`;
  const records = auditState.action ? auditState.records.filter((r) => r.action === auditState.action) : auditState.records;
  if (!records.length) return `<div class="empty-state"><strong>No events</strong>${auditState.action ? "No loaded event matches this filter." : "Nothing has been recorded yet."}</div>`;
  return `<div class="table-wrap"><table class="data-table audit-table"><thead><tr><th scope="col">#</th><th scope="col">Time</th><th scope="col">Event</th><th scope="col">Actor</th><th scope="col">Target</th><th scope="col">Detail</th></tr></thead><tbody>${rowsMarkup(records)}</tbody></table></div>
    ${auditState.more ? '<div class="panel-foot"><button class="button" type="button" data-audit-more>Load older events</button></div>' : ""}`;
}

export function recentAudit() {
  if (auditState.error) return `<div class="empty-state error-state"><strong>Audit log unavailable</strong>${esc(auditState.error)}</div>`;
  if (!auditState.records) return `<div class="empty-state"><span class="loader"></span><strong>Loading</strong></div>`;
  const recent = auditState.records.slice(0, 6);
  if (!recent.length) return `<div class="empty-state"><strong>No events yet</strong></div>`;
  return `<ul class="timeline">${recent.map((r) => `<li><span class="dot ${TONE[r.action] === "live" ? "accent" : TONE[r.action] || ""}"></span><div><strong>${esc(actionLabel(r.action))}</strong><small>${esc(r.actor_username || "—")}${r.target_username && r.target_username !== r.actor_username ? ` → ${esc(r.target_username)}` : ""} · ${esc(stampSeconds(r.at))}</small></div></li>`).join("")}</ul>`;
}

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-audit-more]")) loadAudit({ append: true });
});
document.addEventListener("change", (event) => {
  if (event.target.id !== "audit-action") return;
  auditState.action = event.target.value;
  renderAudit();
  document.dispatchEvent(new CustomEvent("johanna:audit-loaded"));
});
